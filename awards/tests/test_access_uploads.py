import io,tempfile,os
from pathlib import Path
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from .utils import TEMPLATE_SETTINGS,TEST_TEMP_DIR
from . import test_workflow

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class UploadSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        self.temp=tempfile.TemporaryDirectory(dir=TEST_TEMP_DIR)
        self.addCleanup(self.temp.cleanup)
        self.storage=override_settings(MEDIA_ROOT=self.temp.name)
        self.storage.enable()
        self.addCleanup(self.storage.disable)
    def pdf(self,name="proof.pdf"):
        return SimpleUploadedFile(name,b"%PDF-1.4\n1 0 obj <<>> endobj\n%%EOF",content_type="application/pdf")
    def legacy_file(self, upload, kind="evidence"):
        # Only legacy storage is exercised here; the updated public workflow
        # must never be used to bypass the unconditional no-upload policy.
        from awards.uploads import private_upload_batch, validate_private_file
        with private_upload_batch() as store:
            return store(self.entry, validate_private_file(upload, photo=kind=="photo"), kind)
    def test_enabled_evidence_is_private_and_downloadable_only_by_own_link(self):
        self.edition.allow_uploads=True
        self.edition.save()
        self.assertNotContains(self.client.get(self.url),'name="evidence_files"')
        self.assertContains(self.client.post(self.url,{"action":"draft","evidence_files":self.pdf()}),"No file uploads are accepted")
        from awards.models import Evidence
        self.assertFalse(Evidence.objects.exists())
        item=self.legacy_file(self.pdf())
        from urllib.parse import urlsplit
        token=urlsplit(self.url).path.strip("/").split("/")[-1]
        response=self.client.get(f"/nominee/{token}/evidence/{item.pk}/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response["Referrer-Policy"],"no-referrer")
        # Client's stream wrapper resets file_to_stream; keep the file owner.
        stream=response._resource_closers[0].__self__
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        # Consuming the client iterator already closes the response and file.
        # A second close emits request_finished inside the TestCase transaction.
        self.assertTrue(response.closed)
        self.assertTrue(stream.closed)
        self.assertEqual(self.client.get(f"/staff/evidence/{item.pk}/").status_code,302)
        self.assertEqual(self.client.get("/not-public/"+item.file.name).status_code,404)
        self.assertEqual(self.client.get(f"/nominee/{'x'*43}/evidence/{item.pk}/").status_code,404)
    def test_disabled_spoofed_oversized_and_combined_count_rejected(self):
        from awards.models import Evidence
        from awards.uploads import validate_private_file
        from django.core.exceptions import ValidationError
        self.assertContains(self.client.post(self.url,{"action":"draft","evidence_files":self.pdf()}),"No file uploads are accepted")
        self.edition.allow_uploads=True
        self.edition.save()
        bad=SimpleUploadedFile("bad.pdf",b"<script>attack</script>",content_type="application/pdf")
        # Preserve the legacy validator's type/size boundary in addition to
        # proving that HTTP now rejects all uploads, even with the old flag on.
        with self.assertRaisesMessage(ValidationError,"valid PDF"):
            validate_private_file(bad)
        bad.seek(0)
        self.assertContains(self.client.post(self.url,{"action":"draft","evidence_files":bad}),"No file uploads are accepted")
        with override_settings(MAX_PRIVATE_FILE_BYTES=10):
            with self.assertRaisesMessage(ValidationError,"too large"):
                validate_private_file(self.pdf())
            self.assertContains(self.client.post(self.url,{"action":"draft","evidence_files":self.pdf()}),"No file uploads are accepted")
        self.assertContains(self.client.post(self.url,{"action":"draft","evidence_files":self.pdf(),"evidence_links":"\n".join(f"https://example.test/{i}" for i in range(5))}),"No file uploads are accepted")
        self.assertContains(self.client.post(self.url,{"action":"draft","evidence_links":"\n".join(f"https://example.test/{i}" for i in range(6))}),"five evidence links")
        self.assertFalse(Evidence.objects.exists())
        self.assertEqual(list(Path(self.temp.name).rglob("*.pdf")),[])
    def test_photo_is_optional_validated_and_deletion_removes_private_file(self):
        self.edition.allow_uploads=True
        self.edition.save()
        from PIL import Image
        stream=io.BytesIO()
        Image.new("RGB",(8,8),"blue").save(stream,"JPEG")
        photo=SimpleUploadedFile("photo.jpg",stream.getvalue(),content_type="image/jpeg")
        self.assertNotContains(self.client.get(self.url),'name="photo"')
        self.assertContains(self.client.post(self.url,{"action":"draft","photo":photo}),"No file uploads are accepted")
        from awards.models import Evidence
        from awards.uploads import validate_private_file
        from django.core.exceptions import ValidationError
        self.assertFalse(Evidence.objects.exists())
        with self.assertRaisesMessage(ValidationError,"valid JPEG or PNG"):
            validate_private_file(SimpleUploadedFile("bad.jpg",b"not an image"),photo=True)
        photo.seek(0)
        item=self.legacy_file(photo,kind="photo")
        path=Path(item.file.path)
        self.assertTrue(path.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.url,{"action":"draft","remove_evidence":[item.pk]}).status_code,302)
        self.assertFalse(Evidence.objects.filter(pk=item.pk).exists())
        self.assertFalse(path.exists())

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class JudgeSlice(TestCase):
    def setUp(self):
        test_workflow.NomineeResponseSlice.setUp(self)
        self.user=get_user_model().objects.create_user("synthetic-judge",password="Synthetic-test-only-7!fX")
    def test_read_only_scoped_completed_entries_and_conflict_flag(self):
        self.assertEqual(self.client.get("/judge/").status_code,302)
        from awards.models import JudgeAssignment,ConflictFlag
        JudgeAssignment.objects.create(judge=self.user,category=self.category)
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get("/judge/"),"Synthetic nominee")
        self.client.logout()
        self.client.post(self.url,self.complete)
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/judge/"),"Synthetic nominee")
        detail=f"/judge/{self.entry.pk}/"
        self.assertContains(self.client.get(detail),"Real change")
        self.assertNotContains(self.client.get(detail),"nominator@example.test")
        self.assertEqual(self.client.post(detail,{"status":"winner"}).status_code,400)
        self.assertEqual(self.client.post(detail,{"action":"conflict","note":"I know this nominee"}).status_code,302)
        self.assertEqual(ConflictFlag.objects.get().judge,self.user)
        for unused in range(2):
            self.assertEqual(self.client.get(detail).status_code,404)
            self.assertEqual(self.client.post(detail,{"status":"winner"}).status_code,404)
            self.assertEqual(self.client.post(detail,{"action":"conflict","note":"Overwrite"}).status_code,404)
        self.assertNotContains(self.client.get("/judge/"),"Synthetic nominee")
        self.assertEqual(ConflictFlag.objects.get().note,"I know this nominee")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status,"complete")
        JudgeAssignment.objects.all().delete()
        self.assertEqual(self.client.get(detail).status_code,404)
    def test_non_organiser_cannot_export_or_read_outbox(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/staff/export/").status_code,403)
        self.assertEqual(self.client.get("/staff/outbox/").status_code,403)

@override_settings(TEMPLATES=TEMPLATE_SETTINGS,DEBUG=True)
class FestivalSlice(TestCase):
    def test_interest_saved_and_both_emails_queued(self):
        from awards.models import Edition
        Edition.objects.create(slug="fest",label="Festival")
        response=self.client.post("/festival/",{"group_name":"Synthetic group","contact_name":"Contact","email":"group@example.test","contributions":["music","food"],"notes":"Test only","consent":"on"})
        self.assertEqual(response.status_code,302)
        from awards.models import FestivalInterest,Outbox
        self.assertEqual(FestivalInterest.objects.get().contributions,["music","food"])
        self.assertEqual(Outbox.objects.filter(kind__in=["festival_receipt","organiser_festival"]).count(),2)
