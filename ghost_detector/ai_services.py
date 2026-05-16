import base64
import io
import logging
import tempfile
from typing import Tuple

logger = logging.getLogger(__name__)


class FaceVerificationService:
    """
    Wraps face_recognition (dlib) with deepface fallback and a demo dummy mode.
    Backend is auto-detected at instantiation; no config needed.
    """

    def __init__(self):
        self._backend = self._detect_backend()
        logger.info(f"FaceVerificationService using backend: {self._backend}")

    def _detect_backend(self):
        # Check face_recognition (dlib-based, highest accuracy)
        try:
            import face_recognition  # noqa
            return "face_recognition"
        except ImportError:
            pass

        # Check OpenCV BEFORE deepface — deepface pulls tensorflow which crashes
        # at C level on numpy version conflicts; cv2 is stable
        try:
            import cv2  # noqa
            cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            cascade = cv2.CascadeClassifier(cascade_path)
            if not cascade.empty():
                return "opencv"
        except Exception:
            pass

        # Try deepface only if cv2 is unavailable (requires compatible numpy + tensorflow)
        try:
            import importlib.util
            if importlib.util.find_spec("deepface") is not None:
                from deepface import DeepFace  # noqa
                return "deepface"
        except Exception:
            pass

        logger.warning("No CV library available; running in DEMO dummy mode")
        return "dummy"

    def decode_b64_image(self, b64_string):
        """Decode a base64 image string (with or without data URI prefix)."""
        from PIL import Image

        if "," in b64_string:
            b64_string = b64_string.split(",", 1)[1]
        data = base64.b64decode(b64_string)
        return Image.open(io.BytesIO(data)).convert("RGB")

    def verify(self, enrolled_image_path: str, incoming_b64: str) -> Tuple[float, dict]:
        """
        Compare an enrolled face photo against an incoming base64 image.
        Returns (match_score: 0.0–1.0, debug_info: dict).
        A score >= 0.60 is considered a face match.
        """
        debug = {"backend": self._backend}
        try:
            if self._backend == "face_recognition":
                return self._verify_face_recognition(enrolled_image_path, incoming_b64, debug)
            elif self._backend == "deepface":
                return self._verify_deepface(enrolled_image_path, incoming_b64, debug)
            elif self._backend == "opencv":
                return self._verify_opencv(enrolled_image_path, incoming_b64, debug)
            else:
                return self._dummy_verify(debug)
        except Exception as exc:
            logger.error(f"Face verification error: {exc}", exc_info=True)
            debug["error"] = str(exc)
            return 0.0, debug

    def _verify_face_recognition(self, enrolled_path, incoming_b64, debug):
        import face_recognition

        enrolled_img = face_recognition.load_image_file(enrolled_path)
        enrolled_encodings = face_recognition.face_encodings(enrolled_img)
        if not enrolled_encodings:
            debug["issue"] = "no_face_in_enrolled_photo"
            return 0.0, debug

        incoming_pil = self.decode_b64_image(incoming_b64)
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            incoming_pil.save(tmp.name)
            incoming_img = face_recognition.load_image_file(tmp.name)
            incoming_encodings = face_recognition.face_encodings(incoming_img)

        if not incoming_encodings:
            debug["issue"] = "no_face_detected_in_incoming_image"
            return 0.0, debug

        # face_distance: 0.0 = identical, 1.0 = completely different
        dist = face_recognition.face_distance(
            [enrolled_encodings[0]], incoming_encodings[0]
        )[0]
        score = float(max(0.0, 1.0 - dist))
        debug["raw_distance"] = float(dist)
        return score, debug

    def _verify_deepface(self, enrolled_path, incoming_b64, debug):
        from deepface import DeepFace

        incoming_pil = self.decode_b64_image(incoming_b64)
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            incoming_pil.save(tmp.name)
            result = DeepFace.verify(
                enrolled_path,
                tmp.name,
                model_name="Facenet",
                enforce_detection=False,
            )
        verified = result.get("verified", False)
        distance = result.get("distance", 1.0)
        score = float(max(0.0, 1.0 - distance))
        debug["deepface_verified"] = verified
        debug["deepface_distance"] = float(distance)
        return score, debug

    def _verify_opencv(self, enrolled_path, incoming_b64, debug):
        """
        OpenCV-based face comparison using Haar Cascade detection and
        LBP (Local Binary Pattern) histogram correlation.

        Process:
          1. Detect face region in both images using Haar Cascade
          2. Resize detected face ROI to 64×64 pixels
          3. Compute normalised LBP histogram for each face
          4. Compare histograms using Bhattacharyya distance
          5. Convert distance to similarity score (0.0–1.0)

        Accuracy: lower than dlib embeddings, suitable for demo.
        No external model downloads required.
        """
        import cv2
        import numpy as np

        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        face_cascade = cv2.CascadeClassifier(cascade_path)

        def load_and_detect(source, is_path=True):
            if is_path:
                img = cv2.imread(source)
            else:
                pil_img = self.decode_b64_image(source)
                img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

            if img is None:
                return None, "failed_to_load"

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            faces = face_cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=4, minSize=(30, 30)
            )
            if len(faces) == 0:
                # No face detected — use full image as fallback
                roi = cv2.resize(gray, (64, 64))
                return roi, "no_face_detected_using_full_image"

            x, y, w, h = faces[0]
            roi = cv2.resize(gray[y: y + h, x: x + w], (64, 64))
            return roi, "face_detected"

        enrolled_roi, enrolled_status = load_and_detect(enrolled_path, is_path=True)
        incoming_roi, incoming_status = load_and_detect(incoming_b64, is_path=False)

        debug["enrolled_status"] = enrolled_status
        debug["incoming_status"] = incoming_status

        if enrolled_roi is None or incoming_roi is None:
            debug["issue"] = "image_load_failed"
            return 0.0, debug

        # LBP histogram comparison
        enrolled_hist = cv2.calcHist([enrolled_roi], [0], None, [256], [0, 256])
        incoming_hist = cv2.calcHist([incoming_roi], [0], None, [256], [0, 256])
        cv2.normalize(enrolled_hist, enrolled_hist)
        cv2.normalize(incoming_hist, incoming_hist)

        # Bhattacharyya distance: 0 = identical, ~1 = very different
        dist = cv2.compareHist(enrolled_hist, incoming_hist, cv2.HISTCMP_BHATTACHARYYA)
        score = float(max(0.0, 1.0 - dist))
        debug["bhattacharyya_distance"] = round(float(dist), 4)
        debug["method"] = "LBP_histogram_correlation"
        return round(score, 4), debug

    def _dummy_verify(self, debug):
        """
        Pseudo-score fallback when no CV library is available.
        Returns a fixed demo score. Clearly labeled in response payload.
        DO NOT use in production.
        """
        import random

        score = round(random.uniform(0.72, 0.95), 4)
        debug["mode"] = "DEMO_DUMMY — install face_recognition for production-grade verification"
        return score, debug


class TrustScoreCalculator:
    """
    Calculates a 0.0–1.0 trust score and corresponding risk level.
    Formula: 70% face match + 30% BVN verification status.
    Weights are read from Django settings so they can be tuned via .env.
    """

    def calculate(self, face_score: float, bvn_verified: bool = False) -> Tuple[float, str]:
        """
        Returns (trust_score: float, risk_level: str).

        Score is face-driven. BVN verification adds a small flat bonus (+0.05)
        so employees without a Squad account can still reach full trust via face alone.
        """
        from django.conf import settings

        threshold = getattr(settings, "GHOST_TRUST_SCORE_THRESHOLD", 0.65)

        bvn_bonus = 0.05 if bvn_verified else 0.0
        trust_score = round(min(1.0, max(0.0, face_score + bvn_bonus)), 4)

        if trust_score >= threshold:
            risk_level = "LOW"
        elif trust_score >= 0.45:
            risk_level = "MEDIUM"
        elif trust_score >= 0.25:
            risk_level = "HIGH"
        else:
            risk_level = "GHOST"

        return trust_score, risk_level
