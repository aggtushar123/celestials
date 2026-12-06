"""`GET /api/v1/voice/`: whether the app should offer the microphone."""

from django.conf import settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

INPUT_RATE, OUTPUT_RATE = 16000, 24000


class VoiceStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            {
                "enabled": settings.VOICE_ENABLED,
                "path": "/ws/voice/",
                "input_rate": INPUT_RATE,
                "output_rate": OUTPUT_RATE,
                "max_seconds": settings.VOICE_MAX_SECONDS,
            }
        )
