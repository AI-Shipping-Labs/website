"""Shared S3 helpers for recording upload tasks."""

from dataclasses import dataclass
from urllib.parse import urlparse

import boto3
from botocore.config import Config

from integrations.config import get_config

DEFAULT_RECORDINGS_REGION = 'eu-central-1'
RECORDING_CONTENT_TYPE = 'video/mp4'
TRANSCRIPT_CONTENT_TYPE = 'text/vtt; charset=utf-8'
TRANSCRIPT_TEXT_CONTENT_TYPE = 'text/plain; charset=utf-8'


@dataclass(frozen=True)
class RecordingsS3Config:
    bucket: str
    region: str
    access_key_id: str | None
    secret_access_key: str | None


def get_recordings_s3_config():
    """Load recordings S3 settings through runtime integration config."""
    return RecordingsS3Config(
        bucket=get_config('AWS_S3_RECORDINGS_BUCKET'),
        region=get_config(
            'AWS_S3_RECORDINGS_REGION',
            DEFAULT_RECORDINGS_REGION,
        ) or DEFAULT_RECORDINGS_REGION,
        access_key_id=get_config('AWS_ACCESS_KEY_ID'),
        secret_access_key=get_config('AWS_SECRET_ACCESS_KEY'),
    )


def get_recordings_s3_client(config):
    return boto3.client(
        's3',
        region_name=config.region,
        aws_access_key_id=config.access_key_id,
        aws_secret_access_key=config.secret_access_key,
    )


def build_recording_s3_key(event):
    return f'recordings/{event.start_datetime.year}/{event.slug}.mp4'


def build_original_recording_s3_key(event):
    """Private key for a Zoom original archived after an edited attach."""
    return f'recordings/{event.start_datetime.year}/{event.slug}.original.mp4'


def build_edited_recording_s3_key(event, revision_id, sha256_hex):
    """Versioned key for one edited revision; never reuses the Zoom key."""
    return (
        f'recordings/{event.start_datetime.year}/{event.slug}'
        f'.edited-r{revision_id}-{sha256_hex[:12]}.mp4'
    )


def build_transcript_s3_key(event):
    return f'recordings/{event.start_datetime.year}/{event.slug}.vtt'


def build_transcript_text_s3_key(event):
    return f'recordings/{event.start_datetime.year}/{event.slug}.txt'


def build_recording_s3_url(bucket, region, key):
    return f'https://{bucket}.s3.{region}.amazonaws.com/{key}'


def upload_recording_mp4(file_path, config, key):
    """Upload an on-disk MP4. ``file_path`` must be a filesystem path."""
    s3_client = get_recordings_s3_client(config)
    s3_client.upload_file(
        file_path,
        config.bucket,
        key,
        ExtraArgs={
            'ContentType': RECORDING_CONTENT_TYPE,
        },
    )
    return build_recording_s3_url(config.bucket, config.region, key)


def upload_transcript_vtt(raw_vtt, config, key):
    """Upload exact VTT bytes to the private recordings bucket."""
    s3_client = get_recordings_s3_client(config)
    s3_client.put_object(
        Bucket=config.bucket,
        Key=key,
        Body=raw_vtt,
        ContentType=TRANSCRIPT_CONTENT_TYPE,
    )
    return build_recording_s3_url(config.bucket, config.region, key)


def upload_transcript_text(text, config, key):
    """Upload parsed transcript text to the private recordings bucket."""
    body = text if isinstance(text, bytes) else text.encode('utf-8')
    s3_client = get_recordings_s3_client(config)
    s3_client.put_object(
        Bucket=config.bucket,
        Key=key,
        Body=body,
        ContentType=TRANSCRIPT_TEXT_CONTENT_TYPE,
    )
    return build_recording_s3_url(config.bucket, config.region, key)


def extract_s3_key(s3_url, bucket, region):
    prefix = build_recording_s3_url(bucket, region, '')
    if s3_url.startswith(prefix):
        return s3_url[len(prefix):]

    parsed = urlparse(s3_url)
    return parsed.path.lstrip('/')


def build_recording_presigned_url(s3_url, ttl_seconds, config=None):
    """Return a short-lived presigned ``GetObject`` URL for a recording.

    Resolves the object key from ``s3_url`` (the value stored on
    ``Event.recording_s3_url``) via :func:`extract_s3_key`, then mints a
    presigned URL through the same boto3 client the upload path uses. The
    app IAM role already holds ``s3:GetObject`` on the recordings bucket,
    so no new credentials are needed.

    The presigned URL is short-lived (``ttl_seconds``) and MUST only ever
    be used as the redirect target of the authenticated serving endpoint —
    never rendered into HTML. Presigned S3 URLs support HTTP Range requests
    natively, so ``<video>`` scrubbing/seeking works against the redirect.
    """
    if config is None:
        config = get_recordings_s3_config()
    key = extract_s3_key(s3_url, config.bucket, config.region)
    s3_client = get_recordings_s3_client(config)
    return s3_client.generate_presigned_url(
        'get_object',
        Params={'Bucket': config.bucket, 'Key': key},
        ExpiresIn=ttl_seconds,
    )


def _get_presign_put_client(config):
    """Regional, virtual-hosted client so the PUT never hits a redirect."""
    return boto3.client(
        's3',
        region_name=config.region,
        endpoint_url=f'https://s3.{config.region}.amazonaws.com',
        aws_access_key_id=config.access_key_id,
        aws_secret_access_key=config.secret_access_key,
        config=Config(signature_version='s3v4', s3={'addressing_style': 'virtual'}),
    )


def build_recording_presigned_put(key, checksum_sha256_b64, ttl_seconds, config):
    """Return ``(url, headers)`` for a checksum-pinned private MP4 PUT.

    ``Content-Type`` and ``x-amz-checksum-sha256`` are signed headers, so S3
    rejects any body whose SHA-256 differs from the declared digest. The URL
    is for the staff uploader only and must never reach viewer output.
    """
    client = _get_presign_put_client(config)
    url = client.generate_presigned_url(
        'put_object',
        Params={
            'Bucket': config.bucket,
            'Key': key,
            'ContentType': RECORDING_CONTENT_TYPE,
            'ChecksumSHA256': checksum_sha256_b64,
        },
        ExpiresIn=ttl_seconds,
    )
    headers = {
        'Content-Type': RECORDING_CONTENT_TYPE,
        'x-amz-checksum-sha256': checksum_sha256_b64,
    }
    return url, headers


def head_recording_object(key, config):
    """Return S3 ``HeadObject`` metadata including the stored SHA-256.

    Returns ``None`` when the object does not exist.
    """
    from botocore.exceptions import ClientError

    client = get_recordings_s3_client(config)
    try:
        return client.head_object(
            Bucket=config.bucket, Key=key, ChecksumMode='ENABLED',
        )
    except ClientError as exc:
        code = str(exc.response.get('Error', {}).get('Code', ''))
        if code in {'404', 'NoSuchKey', 'NotFound'}:
            return None
        raise


def read_recording_range(key, start, length, config):
    """Read ``length`` bytes at ``start`` from a private recording object."""
    client = get_recordings_s3_client(config)
    end = start + length - 1
    response = client.get_object(
        Bucket=config.bucket, Key=key, Range=f'bytes={start}-{end}',
    )
    body = response['Body']
    try:
        return body.read()
    finally:
        body.close()
