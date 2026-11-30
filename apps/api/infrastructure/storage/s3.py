import logging
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
import time

logger = logging.getLogger(__name__)

# SigV4 rejects longer expiries, so a longer media TTL is clamped to this.
MAX_SIGNED_SECONDS = 7 * 24 * 60 * 60


class S3StorageProvider:
    def __init__(
        self,
        endpoint: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        bucket: str | None = None,
        region: str = "us-east-1",
    ):
        self.endpoint = (
            endpoint
            or os.getenv("AWS_ENDPOINT_URL_S3", "")
            or os.getenv("NEON_STORAGE_ENDPOINT", "")
            or os.getenv("NEON_URL", "")
        ).rstrip("/")
        self.bucket = (
            bucket
            or os.getenv("NEON_STORAGE_BUCKET", "")
            or os.getenv("AWS_BUCKET_NAME", "")
            or os.getenv("AWS_S3_BUCKET", "")
            or "music"
        )
        self.access_key = (
            access_key
            or os.getenv("AWS_ACCESS_KEY_ID", "")
            or os.getenv("NEON_ACCESS_KEY_ID", "")
        )
        self.secret_key = (
            secret_key
            or os.getenv("AWS_SECRET_ACCESS_KEY", "")
            or os.getenv("NEON_SECRET_ACCESS_KEY", "")
        )
        self.session_token = (
            os.getenv("AWS_SESSION_TOKEN", "")
            or os.getenv("NEON_STORAGE_SESSION_TOKEN", "")
        )
        if not self.endpoint:
            raise RuntimeError("NEON_URL or NEON_STORAGE_ENDPOINT is required")
        if not self.access_key or not self.secret_key:
            raise RuntimeError(
                "NEON_ACCESS_KEY_ID and NEON_SECRET_ACCESS_KEY are required"
            )
        options = {
            "endpoint_url": self.endpoint,
            "aws_access_key_id": self.access_key,
            "aws_secret_access_key": self.secret_key,
            "aws_session_token": self.session_token or None,
            "region_name": os.getenv(
                "AWS_REGION",
                os.getenv(
                    "AWS_DEFAULT_REGION",
                    os.getenv("NEON_STORAGE_REGION", region),
                ),
            ),
        }
        self.client = boto3.client(
            "s3", config=Config(s3={"addressing_style": "path"}), **options
        )
        # Presigning gets its own client pinned to SigV4: the default in us-east-1
        # is still the legacy S3 signature, which storage gateways reject on signed
        # URLs. The data plane keeps the signature it already worked with, so a
        # gateway that dislikes SigV4 only affects playback, not uploads.
        self.presign_client = boto3.client(
            "s3",
            config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
            **options,
        )

    def upload(self, key: str, content: bytes, content_type: str) -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
        return key

    def open(self, key: str, start: int | None = None, end: int | None = None):
        kwargs = {"Bucket": self.bucket, "Key": key}
        if start is not None and end is not None:
            kwargs["Range"] = f"bytes={start}-{end}"
        for attempt in range(3):
            try:
                response = self.client.get_object(**kwargs)
                return response["Body"]
            except (BotoCoreError, ClientError) as error:
                code = getattr(error, "response", {}).get("Error", {}).get("Code")
                if code in {"NoSuchKey", "404", "NotFound"}:
                    raise
                if attempt == 2:
                    raise
                time.sleep(0.15 * (attempt + 1))

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.size(key)
            return True
        except ClientError as error:
            code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
            if code in {"NoSuchKey", "404", "NotFound"}:
                return False
            raise

    def size(self, key: str) -> int:
        response = self.client.head_object(Bucket=self.bucket, Key=key)
        return int(response["ContentLength"])

    def signed_url(self, key: str, expires_in: int = 3600) -> str | None:
        """URL the browser can use to download the object straight from S3.

        Signing happens locally, without a request, and the result accepts byte
        ranges like any other S3 GET, so seeking keeps working.
        """
        try:
            return self.presign_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=max(60, min(int(expires_in), MAX_SIGNED_SECONDS)),
            )
        except Exception:  # noqa: BLE001 - playback falls back to the API proxy
            logger.warning("Could not sign %s for direct download", key, exc_info=True)
            return None
