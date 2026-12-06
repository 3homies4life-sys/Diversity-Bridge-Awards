from datetime import timedelta
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from django.db import transaction

from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from awards.models import Edition, Category, Nomination, Outbox
from awards.forms import NominationForm, ResponseForm
from awards import services

@override_settings(DEBUG=True)
class EmailBriefForms(TestCase):
    def setUp(self):
        self.edition=Edition.objects.create(slug='brief',label='Brief')
        self.category=Category.objects.create(edition=self.edition,slug='stone',name='Stone',judging_questions=['First?','Second?','Third?'])
        self.data=dict(nominee_name='Synthetic nominee',nominee_email='nominee@example.test',nominator_name='Synthetic nominator',nominator_email='nominator@example.test',category=self.category.pk,what_changed='Change',who_benefited='People',how_known='Report',consent=True)
    def make_entry(self):
        form=NominationForm(self.data,edition=self.edition)
        self.assertTrue(form.is_valid(),form.errors)
        return services.create_nomination(form.cleaned_data,self.edition)[0]
    def test_initial_three_answers_and_persisted_limits(self):
        form=NominationForm(self.data,edition=self.edition)
        self.assertNotIn('will_last',form.fields)
        self.assertTrue(form.is_valid(),form.errors)
        entry=services.create_nomination(form.cleaned_data,self.edition)[0]
        self.assertEqual(set(entry.nomination_answers),{'what_changed','who_benefited','how_known'})
        self.assertEqual(entry.question_limits_snapshot,[200,200,200])
        self.assertEqual(form.fields['what_changed'].widget.attrs['data-word-limit'],150)
        self.edition.nomination_word_limits['how_known']=2
        self.edition.save()
        form=NominationForm({**self.data,'how_known':'one two three'},edition=self.edition)
        self.assertFalse(form.is_valid())
        self.assertIn('how_known',form.errors)
    def test_configuration_rejects_bad_limits_offsets_and_recipients(self):
        from django.core.exceptions import ValidationError
        for field,value in [('reminder_offsets',[True,-2]),('reminder_offsets',[7,7]),('alert_recipients',{'organiser_nomination':'not-email'}),('nomination_word_limits',{'what_changed':-1}),('response_word_limits',{'what_changed':300})]:
            edition=Edition(slug='config',label='Config')
            setattr(edition,field,value)
            with self.assertRaises(ValidationError,msg=field):
                edition.clean()
        from django.contrib import admin
        from awards.admin import EditionAdmin
        from django.test import RequestFactory
        from django.contrib.auth.models import User
        request=RequestFactory().get('/'); request.user=User(is_superuser=True,is_staff=True)
        form=EditionAdmin(Edition,admin.site).get_form(request)
        self.assertNotIn('retention_days',form.base_fields)
        self.assertNotIn('allow_uploads',form.base_fields)
        self.assertIn('six calendar months',form.base_fields['retention_policy_confirmed'].help_text)

    def test_flagged_judge_is_taken_off_the_entry(self):
        from django.contrib.auth.models import User
        from awards.models import NomineeResponse,JudgeAssignment,ConflictFlag
        entry=self.make_entry()
        Nomination.objects.filter(pk=entry.pk).update(status='complete')
        NomineeResponse.objects.create(nomination=entry,completed_at=timezone.now())
        judge=User.objects.create_user(username='synthetic-judge')
        JudgeAssignment.objects.create(judge=judge,category=self.category)
        self.assertTrue(services.judge_entries(judge).filter(pk=entry.pk).exists())
        services.save_judge_conflict(entry.pk,judge.pk,'Synthetic conflict')
        self.assertFalse(services.judge_entries(judge).filter(pk=entry.pk).exists())

    def test_updated_intake_rejects_nomination_files_and_service_bypass(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.exceptions import ValidationError
        form=NominationForm(self.data,files={'photo':SimpleUploadedFile('legacy.jpg',b'not a picture')},edition=self.edition)
        self.assertFalse(form.is_valid())
        with self.assertRaises(ValidationError):
            services.create_nomination({**self.data,'category':self.category,'who_benefited':'word '*76,'self_nomination':False,'name_permission':False},self.edition)
        entry=self.make_entry()
        invite=Outbox.objects.get(nomination=entry,kind='nominee_invitation')
        token=invite.context['private_url'].rstrip('/').rsplit('/',1)[-1]
        with self.assertRaises(ValidationError):
            services.save_response(entry,{'who_benefited':'word '*151},token=token)
        with self.assertRaises(ValidationError):
            services.save_response(entry,{},final=True,token=token)
        self.assertFalse(hasattr(entry,'response'))

    def test_sponsors_offer_only_headline_and_nine_stones_keep_legacy_data(self):
        from awards.models import Sponsor
        from django.core.exceptions import ValidationError
        choices=dict(Sponsor._meta.get_field('slot_type').choices)
        self.assertNotIn('festival',choices)
        stones=[self.category]
        for i in range(2,11):
            stones.append(Category.objects.create(edition=self.edition,slug=f'stone-{i}',name=f'Stone {i}',position=i))
        for category in stones[:9]:
            Sponsor(edition=self.edition,slot_type='category',category=category,name='Example Partner').full_clean()
        with self.assertRaises(ValidationError):
            Sponsor(edition=self.edition,slot_type='category',category=stones[9],name='Extra').full_clean()
        with self.assertRaises(ValidationError):
            Sponsor(edition=self.edition,slot_type='festival',name='Obsolete').full_clean()

    def test_content_editor_group_cannot_access_private_records_or_settings(self):
        from django.core.management import call_command
        from django.contrib.auth.models import Group, User
        call_command('setup_roles')
        group=Group.objects.filter(name='Awards content editors').first()
        self.assertIsNotNone(group)
        user=User.objects.create_user(username='synthetic-editor',password='Synthetic-test-only-credential',is_staff=True)
        user.groups.add(group)
        for model in ('sitecontent','category','event','programmeitem','sponsor','supporter','makercredit'):
            self.assertTrue(user.has_perm('awards.change_'+model))
        for model in ('nomination','nomineeresponse','evidence','result','outbox','edition','emailtemplate','judgeassignment','conflictflag','festivalinterest','ratebucket'):
            self.assertFalse(user.has_perm('awards.view_'+model))
            self.assertFalse(user.has_perm('awards.change_'+model))
        self.assertFalse(user.has_perm('auth.change_user'))
        self.client.force_login(user)
        from django.urls import reverse
        for name in ('admin:awards_nomination_changelist','admin:awards_result_add','admin:awards_edition_changelist','admin:auth_user_changelist'):
            self.assertEqual(self.client.get(reverse(name)).status_code,403)
        call_command('setup_roles')
        self.assertEqual(Group.objects.filter(name='Awards content editors').count(),1)

    def test_alert_routes_reply_to_capture_and_seed_idempotency(self):
        from django.core.management import call_command
        from email import policy
        from email.parser import BytesParser
        self.edition.alert_recipients={'organiser_nomination':'team@example.test','organiser_complete':'done@example.test','organiser_decline':'decline@example.test','organiser_festival':'culture@example.test'}
        self.edition.save()
        entry=self.make_entry()
        self.assertEqual(Outbox.objects.get(kind='organiser_nomination').recipient,'team@example.test')
        with TemporaryDirectory(prefix='brief-mail-',dir=__import__('os').environ.get('TMPDIR')) as folder:
            with override_settings(VAR_DIR=Path(folder),EMAIL_TRANSPORT='capture'):
                services.process_outbox()
                job=Outbox.objects.get(kind='organiser_nomination')
                message=BytesParser(policy=policy.default).parsebytes((Path(folder)/'captures'/job.capture_path).read_bytes())
                self.assertEqual(str(message['Reply-To']),'bridgebuilders@diversitybridge.org.uk')
                self.assertEqual(job.state,'captured')
        call_command('seed_content',verbosity=0)
        call_command('seed_content',verbosity=0)
        self.edition.refresh_from_db()
        self.assertEqual(self.edition.alert_recipients['organiser_nomination'],'team@example.test')
        self.assertFalse(self.edition.reminders_confirmed)

    def test_retention_rechecks_approval_inside_parent_first_lock(self):
        from datetime import date
        entry=self.make_entry()
        self.edition.awards_night_date=date(2020,1,1)
        self.edition.retention_policy_confirmed=True
        self.edition.save()
        original=services._locked_nomination
        def disarm(pk):
            Edition.objects.filter(pk=self.edition.pk).update(retention_policy_confirmed=False)
            return original(pk)
        with patch('awards.services._locked_nomination',side_effect=disarm):
            self.assertEqual(services.apply_retention(),0)
        entry.refresh_from_db()
        self.assertIsNone(entry.anonymised_at)

    def test_retention_requires_awards_anchor_not_creation_age(self):
        from datetime import date
        entry=self.make_entry()
        self.edition.retention_days=0
        self.edition.retention_policy_confirmed=True
        self.edition.save()
        self.assertEqual(services.apply_retention(),0)
        self.edition.awards_night_date=date(2024,8,31)
        self.edition.save()
        with __import__('unittest').mock.patch('awards.services.timezone.now',return_value=timezone.make_aware(__import__('datetime').datetime(2025,2,27,12))):
            self.assertEqual(services.apply_retention(),0)
        with __import__('unittest').mock.patch('awards.services.timezone.now',return_value=timezone.make_aware(__import__('datetime').datetime(2025,2,28,12))):
            self.assertEqual(services.apply_retention(),1)
        entry.refresh_from_db()
        self.assertEqual(entry.nominee_email,'')
        self.assertFalse(Outbox.objects.filter(nomination=entry).exists())

    def test_reminders_require_confirmation_dedupe_two_stages_and_overdue_privacy(self):
        entry=self.make_entry()
        self.edition.response_deadline=timezone.now()+timedelta(days=6)
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),0)
        self.edition.reminders_confirmed=True
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),1)
        self.assertEqual(services.schedule_reminders(),0)
        self.edition.response_deadline=timezone.now()+timedelta(days=1)
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),2)
        self.edition.response_deadline=timezone.now()-timedelta(seconds=1)
        self.edition.save()
        self.assertEqual(services.schedule_reminders(),1)
        self.assertEqual(services.schedule_reminders(),0)
        job=Outbox.objects.get(kind='overdue_note')
        self.assertEqual(job.recipient,entry.nominator_email)
        self.assertNotIn('private_url',job.context)
        self.assertNotIn('answers',job.context)

    def test_nominee_limits_snapshots_drafts_and_no_uploads(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        entry=self.make_entry()
        self.edition.allow_uploads=True
        self.edition.save()
        entry.edition=self.edition
        form=ResponseForm(entry=entry)
        self.assertNotIn('photo',form.fields)
        self.assertNotIn('evidence_files',form.fields)
        expected={'what_changed':300,'who_benefited':150,'how_known':200,'will_last':150,'beneficiary_quote':20,'category_0':200}
        for key,limit in expected.items():
            self.assertEqual(form.fields[key].widget.attrs['data-word-limit'],limit)
            bad=ResponseForm({key:'word '*(limit+1),'quote_permission':True},entry=entry)
            self.assertFalse(bad.is_valid())
            self.assertIn(key,bad.errors)
        self.assertTrue(ResponseForm({},entry=entry).is_valid())
        self.assertFalse(ResponseForm({},entry=entry,final=True).is_valid())
        self.category.question_word_limits=[5,6,7]
        self.category.save()
        entry.refresh_from_db()
        self.assertEqual(ResponseForm(entry=entry).fields['category_0'].widget.attrs['data-word-limit'],200)
        upload=SimpleUploadedFile('sample.txt',b'Synthetic')
        bad=ResponseForm({},files={'photo':upload},entry=entry)
        self.assertFalse(bad.is_valid())
        self.assertNotIn('files',form.fields['evidence_links'].label)
        self.assertFalse(ResponseForm({'evidence_links':'\n'.join(['https://example.test/report']*6)},entry=entry).is_valid())

@override_settings(DEBUG=True)
class EmailBriefRetentionTransactions(TransactionTestCase):
    setUp=EmailBriefForms.setUp
    make_entry=EmailBriefForms.make_entry
    def test_legacy_upgrade_preserves_answers_files_and_sponsors_disarms_old_policy(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        executor=MigrationExecutor(connection)
        latest=executor.loader.graph.leaf_nodes('awards')
        old=[('awards','0010_upgrade_stock_email_details')]
        try:
            executor.migrate(old)
            apps=executor.loader.project_state(old).apps
            OldEdition=apps.get_model('awards','Edition'); OldCategory=apps.get_model('awards','Category')
            old_edition=OldEdition.objects.create(slug='legacy-upgrade',label='Legacy',is_current=False,allow_uploads=True,retention_policy_confirmed=True,retention_days=1)
            category=OldCategory.objects.create(edition=old_edition,slug='legacy',name='Legacy',judging_questions=['Saved A','Saved B','Saved C'])
            old_entry=apps.get_model('awards','Nomination').objects.create(edition=old_edition,category=category,nominee_name='Legacy synthetic',nominee_email='legacy@example.test',nominator_name='Synthetic',nominator_email='n@example.test',nomination_answers={'will_last':'Preserved legacy answer'},question_snapshot=['Original saved question'],fingerprint='legacy-migration-fixture',token_expires_at=timezone.now())
            evidence=apps.get_model('awards','Evidence').objects.create(nomination=old_entry,file='entries/legacy/preserved.pdf',original_name='preserved.pdf',content_type='application/pdf')
            sponsor=apps.get_model('awards','Sponsor').objects.create(edition=old_edition,slot_type='festival',name='Legacy example',logo='public-logos/legacy.png')
            executor=MigrationExecutor(connection); executor.migrate(latest)
            from awards.models import Evidence, Sponsor
            upgraded=Edition.objects.get(pk=old_edition.pk)
            self.assertFalse(upgraded.allow_uploads)
            self.assertFalse(upgraded.retention_policy_confirmed)
            self.assertFalse(upgraded.reminders_confirmed)
            entry=Nomination.objects.get(pk=old_entry.pk)
            self.assertEqual(entry.question_snapshot,['Original saved question'])
            self.assertEqual(entry.question_limits_snapshot,[200])
            self.assertEqual(entry.nomination_answers,{'will_last':'Preserved legacy answer'})
            self.assertEqual(Evidence.objects.get(pk=evidence.pk).file.name,'entries/legacy/preserved.pdf')
            self.assertEqual(Sponsor.objects.get(pk=sponsor.pk).slot_type,'festival')
            self.assertEqual(Sponsor.objects.get(pk=sponsor.pk).logo.name,'public-logos/legacy.png')
        finally:
            MigrationExecutor(connection).migrate(latest)

    def test_retention_archive_survives_commit_but_erases_private_payloads(self):
        from datetime import date
        from django.core.files.base import ContentFile
        from awards.models import NomineeResponse, Result, Evidence, ConflictFlag
        entry=self.make_entry()
        Nomination.objects.filter(pk=entry.pk).update(status='shortlisted')
        NomineeResponse.objects.create(nomination=entry,completed_at=timezone.now(),publication_consent=True,beneficiary_quote='Approved public quote',quote_permission=True,answers={'what_changed':'PRIVATE'})
        result=Result.objects.create(nomination=entry,edition=self.edition,category=self.category,kind='finalist',name='Approved display',summary='Approved summary',approved=True,quote='Approved public quote')
        from django.contrib.admin.models import LogEntry, CHANGE
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.auth.models import User
        actor=User.objects.create_user(username='audit-fixture')
        LogEntry.objects.create(user=actor,content_type=ContentType.objects.get_for_model(result),object_id=str(result.pk),object_repr='PRIVATE audit payload',action_flag=CHANGE,change_message='PRIVATE original draft')
        self.edition.awards_night_date=date(2020,1,31)
        self.edition.results_stage='winners'
        self.edition.retention_policy_confirmed=True
        self.edition.save()
        with TemporaryDirectory(prefix='brief-retention-',dir=__import__('os').environ.get('TMPDIR')) as folder:
            root=Path(folder)
            with override_settings(MEDIA_ROOT=root/'media',VAR_DIR=root):
                evidence=Evidence.objects.create(nomination=entry,file=ContentFile(b'PRIVATE',name='legacy.pdf'),original_name='legacy.pdf',content_type='application/pdf')
                evidence_path=Path(evidence.file.path)
                job=Outbox.objects.filter(nomination=entry).first()
                captures=root/'captures'; captures.mkdir()
                capture=captures/f'outbox-{job.pk}.eml'; capture.write_bytes(b'PRIVATE')
                with self.assertRaises(RuntimeError):
                    with transaction.atomic():
                        services.apply_retention()
                        raise RuntimeError('rollback')
                self.assertTrue(evidence_path.exists())
                self.assertTrue(capture.exists())
                self.assertTrue(NomineeResponse.objects.filter(nomination=entry).exists())
                self.assertEqual(services.apply_retention(),1)
                self.assertFalse(evidence_path.exists())
                self.assertFalse(capture.exists())
        self.assertTrue(__import__('awards.models',fromlist=['Result']).Result.objects.filter(pk=result.pk).exists())
        result.refresh_from_db(); entry.refresh_from_db()
        self.assertFalse(LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(result),object_id=str(result.pk)).exists())
        self.assertTrue(result.archived_public)
        self.assertEqual(result.name,'Approved display')
        self.assertEqual(list(services.public_results(self.edition).values_list('pk',flat=True)),[result.pk])
        self.assertFalse(NomineeResponse.objects.filter(nomination=entry).exists())
        self.assertEqual(entry.nominee_email,'')
        self.assertEqual(entry.nomination_answers,{})
        # Explicit erasure still removes the public archive as requested.
        services.anonymise_nomination(entry)
        self.assertFalse(Result.objects.filter(pk=result.pk).exists())


