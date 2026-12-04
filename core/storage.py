from io import BytesIO

from django.core.files.storage import Storage
from django.urls import reverse
from vercel.blob import sync as blob


class VercelBlobStorage(Storage):
    def _open(self, name, mode="rb"):
        if mode not in ("rb", "r"):
            raise ValueError("Vercel Blob files are read-only through this storage.")
        try:
            return BytesIO(blob.get_blob(name, access="private").body)
        except blob.BlobNotFoundError as exc:
            raise FileNotFoundError(name) from exc

    def _save(self, name, content):
        file_obj = getattr(content, "file", content)
        file_obj.seek(0)
        try:
            result = blob.put_blob(
                name,
                file_obj,
                access="private",
                content_length=getattr(content, "size", None),
                content_type=getattr(content, "content_type", None),
            )
        finally:
            file_obj.seek(0)
        return result.pathname

    def delete(self, name):
        blob.delete_blob(name)

    def exists(self, name):
        try:
            blob.head_blob(name)
        except blob.BlobNotFoundError:
            return False
        return True

    def size(self, name):
        return blob.head_blob(name).size

    def url(self, name):
        return reverse("private-media-download", kwargs={"path": name})
