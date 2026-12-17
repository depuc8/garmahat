"""Synthesize scripted test notes to OGG Opus using Amazon Polly."""
import json
from pathlib import Path
import boto3

ROOT = Path(__file__).parent
OUT = ROOT / "voice"
REGION = "ap-south-1"
VOICE = "Kajal"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    scripts = json.loads((ROOT / "voice_notes.json").read_text(encoding="utf-8"))
    polly = boto3.client("polly", region_name=REGION)
    for item in scripts:
        response = polly.synthesize_speech(Text=item["text"], OutputFormat="ogg_vorbis", VoiceId=VOICE, Engine="neural", LanguageCode=item["language"])
        (OUT / f"{item['id']}.ogg").write_bytes(response["AudioStream"].read())


if __name__ == "__main__":
    main()
