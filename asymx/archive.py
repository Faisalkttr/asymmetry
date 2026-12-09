import os
import boto3

def enabled():
    return all(os.environ.get(k) for k in ("OBJ_ENDPOINT","OBJ_ACCESS_KEY","OBJ_SECRET_KEY","OBJ_BUCKET"))

def put_filing(accession, content):
    if not enabled():
        return False
    s3 = boto3.client("s3", endpoint_url=os.environ["OBJ_ENDPOINT"],
                      aws_access_key_id=os.environ["OBJ_ACCESS_KEY"],
                      aws_secret_access_key=os.environ["OBJ_SECRET_KEY"])
    s3.put_object(Bucket=os.environ["OBJ_BUCKET"], Key=f"filings/{accession}.html",
                  Body=content.encode("utf-8"), ContentType="text/html")
    return True