import io,warnings
from pathlib import Path
from PIL import Image,UnidentifiedImageError
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError

class BoundedImageBuffer(io.BytesIO):
    def write(self, data):
        if self.tell()+len(data)>settings.MAX_PRIVATE_FILE_BYTES:
            raise ValidationError("Encoded image is too large for the configured stored-file limit.")
        return super().write(data)

def validate_private_file(upload,photo=False):
    if upload.size>settings.MAX_PRIVATE_FILE_BYTES:
        raise ValidationError("This file is too large (maximum 5 MiB, or the configured local limit).")
    suffix=Path(upload.name).suffix.lower()
    upload.seek(0)
    raw=upload.read()
    upload.seek(0)
    if suffix==".pdf" and not photo:
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-1024:]:
            raise ValidationError("Upload a valid PDF document.")
        upload.content_type="application/pdf"
        return upload
    if suffix not in {".jpg",".jpeg",".png"}:
        raise ValidationError("Use PDF, JPEG or PNG evidence; photos must be JPEG or PNG.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            image=Image.open(io.BytesIO(raw))
            if image.format not in {"PNG","JPEG"} or image.width*image.height>25000000:
                raise ValueError()
            image.load()
            # Re-encode to discard metadata and content appended after the image.
            target=BoundedImageBuffer()
            if image.mode not in {"RGB","RGBA"}:
                image=image.convert("RGB")
            image.save(target,format="PNG")
            if target.getbuffer().nbytes>settings.MAX_PRIVATE_FILE_BYTES:
                raise ValidationError("Encoded image is too large for the configured stored-file limit.")
            return SimpleUploadedFile(Path(upload.name).stem+".png",target.getvalue(),content_type="image/png")
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise ValidationError("Upload a valid JPEG or PNG image of at most 25 million pixels.")


from contextlib import contextmanager
import os
import shutil
import time
from django.db import transaction
from django.db.models import F


def _private_path(name):
    from .models import Evidence
    root=Path(Evidence._meta.get_field("file").storage.path("")).resolve()
    path=(root/name).resolve()
    if not path.is_relative_to(root) or path==root:
        raise ValueError("Private file path outside storage root")
    return path


@contextmanager
def private_upload_batch():
    """Stage, fsync and atomically publish; unwind writes on service failure.

    A surrounding caller can still roll back later or crash. Reconciliation
    removes those unreferenced files; no database row refers to a partial write.
    """
    written=[]
    def store(entry,upload,kind="evidence"):
        from .models import Evidence,private_upload
        item=Evidence(nomination=entry,kind=kind,original_name=upload.name[:180],content_type=upload.content_type)
        name=private_upload(item,upload.name)
        final=_private_path(name)
        stage=_private_path(".staging/"+name+".part")
        written.extend([stage,final])
        stage.parent.mkdir(parents=True,exist_ok=True)
        final.parent.mkdir(parents=True,exist_ok=True)
        with stage.open("xb") as output:
            for chunk in upload.chunks():
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        os.replace(stage,final)
        item.file=name
        item.save(force_insert=True)
        return item
    try:
        yield store
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise


def delete_private_evidence(queryset):
    """Keep existing files intact until row deletion actually commits."""
    files=[item.file for item in queryset if item.file]
    # Existing post_delete hooks must not unlink files before transaction outcome.
    queryset.update(file="")
    queryset.delete()
    def cleanup():
        for field in files:
            field.delete(save=False)
    transaction.on_commit(cleanup,robust=True)


def purge_nomination_directory(pk):
    for prefix in ("entries", ".staging/entries"):
        directory=_private_path(f"{prefix}/{int(pk)}")
        if directory.exists():
            shutil.rmtree(directory)


def reconcile_private_uploads(min_age_seconds=3600):
    """Remove aged crash/outer-rollback orphans; preserve referenced live files.

    Only the private entries/staging namespaces are scanned, never public logos.
    Per-entry write fences coordinate with the response and deletion services.
    """
    from .models import Evidence,Nomination
    if min_age_seconds<0:
        raise ValueError("Minimum age cannot be negative")
    removed=0
    cutoff=time.time()-min_age_seconds
    for prefix in ("entries", ".staging/entries"):
        base=_private_path(prefix)
        if not base.exists():
            continue
        for directory in base.iterdir():
            if not directory.is_dir() or directory.is_symlink() or not directory.name.isdecimal():
                continue
            with transaction.atomic():
                # UPDATE is also a real write fence on SQLite (no row locks).
                Nomination.objects.filter(pk=int(directory.name)).update(updated_at=F("updated_at"))
                entry=Nomination.objects.select_for_update().filter(pk=int(directory.name)).first()
                live=bool(entry and not entry.anonymised_at)
                referenced=set(Evidence.objects.filter(nomination_id=int(directory.name)).values_list("file",flat=True)) if live else set()
                for path in directory.rglob("*"):
                    if not path.is_file() or path.is_symlink() or path.stat().st_mtime>cutoff:
                        continue
                    name=f"entries/{directory.name}/{path.relative_to(directory).as_posix()}"
                    if prefix=="entries" and name in referenced:
                        continue
                    path.unlink()
                    removed+=1
                for path in sorted(directory.rglob("*"),key=lambda p:len(p.parts),reverse=True):
                    if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
                        path.rmdir()
                if not any(directory.iterdir()):
                    directory.rmdir()
    return removed
