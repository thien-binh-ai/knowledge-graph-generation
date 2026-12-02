"""Copies of uploaded document files in SILO (S3-compatible). Postgres stays the source the parser reads."""

import mimetypes
from functools import cache

from kg.shared import settings


@cache
def _client():
    import boto3

    return boto3.client("s3", endpoint_url=settings.SILO_ENDPOINT, aws_access_key_id=settings.SILO_USER,
                        aws_secret_access_key=settings.SILO_PASSWORD, region_name="us-east-1")


def put(key: str, filename: str, content: bytes) -> None:
    """No-op when SILO is not configured; raises when it is and the put fails, so the caller's transaction rolls back."""
    if not settings.SILO_ENDPOINT:
        return
    _client().put_object(Bucket=settings.SILO_BUCKET, Key=key, Body=content,
                         ContentType=mimetypes.guess_type(filename)[0] or "application/octet-stream")
