"""ASGI entry point for uvicorn: the real app with the MediaPipe estimator."""

from swing.api.app import create_app
from swing.config import Settings
from swing.pose.mediapipe_estimator import MediaPipeEstimator

_settings = Settings.from_env()
app = create_app(_settings, lambda: MediaPipeEstimator(_settings.model_path))
