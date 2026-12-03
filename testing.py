import os
import uuid

import boto3
import requests
from dotenv import load_dotenv

load_dotenv()

region = os.getenv("AWS_REGION")
bucket = os.getenv("AWS_S3_BUCKET")

if not region or not bucket:
    raise ValueError("Missing AWS_REGION or AWS_S3_BUCKET in .env")

# 1. Connect to S3
s3 = boto3.client("s3", region_name=region)

# 2. Create a unique test file
key = f"test-uploads/{uuid.uuid4()}.txt"
content = b"Hello from my FastAPI S3 integration!"

# 3. Generate a temporary upload URL
url = s3.generate_presigned_url(
    "put_object",
    Params={
        "Bucket": bucket,
        "Key": key,
        "ContentType": "text/plain",
    },
    ExpiresIn=300,
)

# 4. Upload the file using the temporary URL
response = requests.put(
    url,
    data=content,
    headers={"Content-Type": "text/plain"},
)

if response.status_code != 200:
    raise Exception(
        f"Upload failed: {response.status_code} {response.text}"
    )

print("SUCCESS: File uploaded to S3!")

# 5. Verify that the file exists
s3.head_object(Bucket=bucket, Key=key)

print("SUCCESS: File verified in S3!")
print(f"Bucket: {bucket}")
print(f"Region: {region}")
print(f"Object key: {key}")

# 6. Clean up the test file
s3.delete_object(Bucket=bucket, Key=key)

print("SUCCESS: Test file deleted.")