"""Case-owned copies of the visual input actually cited by the provider."""

import base64
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def preserve_image(job, result, payload):
    locator = result.locator
    if locator.get("kind") != "image":
        return
    image = base64.b64decode(payload.images_b64[locator["image"] - 1], validate=True)
    if hashlib.sha256(image).hexdigest() != locator["sha256"]:
        raise ValueError("Checked visual input no longer matches")
    folder = Path(job.output_folder) / "evidence-images"
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / (locator["sha256"] + ".jpg")
    with NamedTemporaryFile(dir=folder, delete=False) as handle:
        scratch = Path(handle.name)
    try:
        scratch.write_bytes(image)
        os.replace(scratch, destination)
    finally:
        scratch.unlink(missing_ok=True)
