import os

def enabled():
    return all(os.environ.get(k) for k in ("OBJ_ENDPOINT","OBJ_ACCESS_KEY","OBJ_SECRET_KEY","OBJ_BUCKET"))

def put_filing(accession, content):
    if not enabled():
        return False
    import boto3
    s3 = boto3.client("s3", endpoint_url=os.environ["OBJ_ENDPOINT"],
                      aws_access_key_id=os.environ["OBJ_ACCESS_KEY"],
                      aws_secret_access_key=os.environ["OBJ_SECRET_KEY"])
    s3.put_object(Bucket=os.environ["OBJ_BUCKET"], Key=f"filings/{accession}.html",
                  Body=content.encode("utf-8"), ContentType="text/html")
    return True

class S3Store:
    """Minimal S3-compatible object store (Cloudflare R2, Backblaze B2, MinIO ...).
    boto3 is imported lazily so the rest of the system does not depend on it."""

    def __init__(self):
        import boto3
        self.bucket = os.environ["OBJ_BUCKET"]
        self.s3 = boto3.client("s3", endpoint_url=os.environ["OBJ_ENDPOINT"],
                               aws_access_key_id=os.environ["OBJ_ACCESS_KEY"],
                               aws_secret_access_key=os.environ["OBJ_SECRET_KEY"])

    def put(self, key, body, content_type="application/octet-stream"):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=content_type)

    def get(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key):
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False
