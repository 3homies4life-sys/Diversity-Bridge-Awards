"""Brief physical pp5–6/12, returned Q20–23: synthetic mail only."""
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from datetime import timedelta
from awards import services
from awards.models import Edition, Category, EmailTemplate, Outbox
from awards.mailing import render_email


@override_settings(DEBUG=True)
class EmailBriefAlignmentTests(TestCase):
    def setUp(self):
        self.edition = Edition.objects.create(slug='email-alignment', label='Synthetic edition', response_deadline=timezone.now()+timedelta(days=14))
        self.category = Category.objects.create(edition=self.edition, slug='synthetic', name='Synthetic award', judging_questions=['One?', 'Two?', 'Three?'])

    def entry(self, permission=False, suffix=''):
        data=dict(nominee_name='Synthetic nominee'+suffix, nominee_email='nominee@example.test', nominator_name='Synthetic private nominator', nominator_email='nominator@example.test', category=self.category, what_changed='Change', who_benefited='People', how_known='Report', consent=True, name_permission=permission, self_nomination=False)
        return services.create_nomination(data, self.edition)[0]

    def body(self, job):
        return render_email(EmailTemplate.objects.get(key=job.kind), job.context)[1]

    def test_permission_attribution_and_unapproved_deadline_remain_honest(self):
        entry=self.entry(permission=True)
        body=self.body(Outbox.objects.get(nomination=entry,kind='nominee_invitation'))
        self.assertIn('Nominated by '+entry.nominator_name,body)
        self.edition.response_deadline=None;self.edition.save()
        entry=self.entry(suffix=' pending')
        body=self.body(Outbox.objects.get(nomination=entry,kind='nominee_invitation'))
        self.assertIn('live deadline not yet agreed',body)
        self.assertNotIn('Nominated by',body)

    def test_all_message_types_capture_preserves_routing_privacy_and_workflow(self):
        self.exercise_messages('capture')

    def test_all_message_types_real_loopback_smtp_envelope_and_headers(self):
        self.exercise_messages('smtp')

    def exercise_messages(self,transport):
        import os, tempfile, socketserver, threading
        from pathlib import Path
        from email import policy
        from email.parser import BytesParser
        from . import test_automation
        from awards.mailing import DEFAULT_EMAILS
        alerts={'organiser_nomination':'new@example.test','organiser_complete':'done@example.test','organiser_decline':'decline@example.test','organiser_festival':'culture@example.test'}
        self.edition.alert_recipients=alerts
        self.edition.reply_to_email='reply@example.test'
        self.edition.judging_timing='Synthetic approved judging window.'
        self.edition.festival_showcase_details='Synthetic approved private showcase instructions.'
        self.edition.save()
        allowed=set(alerts.values())|{'nominee@example.test','nominator@example.test','group@example.test'}
        class EnvelopeHandler(test_automation.SMTPHandler):
            def handle(handler):
                handler.wfile.write(b'220 localhost synthetic SMTP\r\n')
                while True:
                    line=handler.rfile.readline()
                    if not line:return
                    cmd=line.upper()
                    if cmd.startswith(b'MAIL FROM:'):
                        value=line.decode().split('<',1)[1].split('>',1)[0]
                        handler.server.senders.append(value)
                        if value!='sender@example.test':
                            handler.wfile.write(b'550 synthetic sender only\r\n');continue
                    if cmd.startswith(b'RCPT TO:'):
                        value=line.decode().split('<',1)[1].split('>',1)[0]
                        handler.server.recipients.append(value)
                        if value not in allowed:
                            handler.wfile.write(b'550 synthetic recipients only\r\n');continue
                    if cmd.startswith(b'DATA'):
                        handler.wfile.write(b'354 send data\r\n');data=[]
                        while True:
                            piece=handler.rfile.readline()
                            if piece in {b'.\r\n',b''}:break
                            data.append(piece)
                        handler.server.messages.append(b''.join(data));handler.wfile.write(b'250 accepted\r\n')
                    elif cmd.startswith(b'QUIT'):
                        handler.wfile.write(b'221 bye\r\n');return
                    else:handler.wfile.write(b'250 localhost\r\n')
        server=socketserver.ThreadingTCPServer(('127.0.0.1',0),EnvelopeHandler)
        server.messages=[];server.recipients=[];server.senders=[]
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
                with override_settings(VAR_DIR=Path(folder),EMAIL_TRANSPORT=transport,DEFAULT_FROM_EMAIL='sender@example.test',EMAIL_HOST='127.0.0.1',EMAIL_PORT=server.server_address[1],EMAIL_USE_TLS=False,EMAIL_USE_SSL=False,EMAIL_HOST_USER='',EMAIL_HOST_PASSWORD=''):
                    entry=self.entry()
                    invitation=Outbox.objects.get(nomination=entry,kind='nominee_invitation')
                    private_url=invitation.context['private_url'];token=private_url.rstrip('/').rsplit('/',1)[-1]
                    self.assertEqual(services.process_outbox(),3)
                    entry.refresh_from_db();self.assertEqual(entry.status,'emailed' if transport=='smtp' else 'nominated')
                    services.save_response(entry,{'what_changed':'PRIVATE DRAFT'},token=token)
                    self.assertEqual(services.process_outbox(),0)
                    self.assertFalse(Outbox.objects.filter(kind='response_receipt').exists())
                    self.edition.response_deadline=timezone.now()+timedelta(days=1);self.edition.reminders_confirmed=True;self.edition.save()
                    self.assertEqual(services.schedule_reminders(),2)  # Explicit existing catch-up policy, not newly approved.
                    self.assertEqual(services.schedule_reminders(),0)
                    self.assertEqual(services.process_outbox(),2)
                    complete=dict(what_changed='PRIVATE RESPONSE',who_benefited='People',how_known='Report',will_last='Plans',category_0='One',category_1='Two',category_2='Three',contact_permission=True,accuracy_consent=True)
                    services.save_response(entry,complete,final=True,token=token)
                    services.save_response(entry,complete,final=True,token=token)
                    self.assertEqual(services.process_outbox(),2)
                    self.assertEqual(services.schedule_reminders(),0)
                    services.transition_status(entry,'shortlisted');services.transition_status(entry,'finalist')
                    self.assertEqual(services.process_outbox(),1)
                    declined=self.entry(suffix=' decline')
                    declined_invite=Outbox.objects.get(nomination=declined,kind='nominee_invitation')
                    declined_token=declined_invite.context['private_url'].rstrip('/').rsplit('/',1)[-1]
                    services.decline_entry(declined,token=declined_token)
                    self.assertFalse(Outbox.objects.filter(nomination=declined,kind='nominee_invitation').exists())
                    self.assertEqual(services.process_outbox(),4)
                    self.entry(suffix=' overdue')
                    self.assertEqual(services.process_outbox(),3)
                    self.edition.response_deadline=timezone.now()-timedelta(seconds=1);self.edition.save()
                    self.edition.reminders_confirmed=False;self.edition.save()
                    self.assertEqual(services.schedule_reminders(),0)  # Existing overdue/approval coupling preserved.
                    self.edition.reminders_confirmed=True;self.edition.save()
                    self.assertEqual(services.schedule_reminders(),1)
                    self.assertEqual(services.process_outbox(),1)
                    services.create_festival_interest(dict(group_name='Synthetic group',contact_name='Synthetic contact',email='group@example.test',contributions=['story'],notes='',consent=True),self.edition)
                    self.assertEqual(services.process_outbox(),2)
                    jobs=list(Outbox.objects.order_by('created_at'))
                    self.assertEqual({j.kind for j in jobs},set(DEFAULT_EMAILS))
                    if transport=='capture':
                        messages=[BytesParser(policy=policy.default).parsebytes((Path(folder)/'captures'/j.capture_path).read_bytes()) for j in jobs]
                    else:
                        by_id={str(m['Message-ID']):m for m in [BytesParser(policy=policy.default).parsebytes(b) for b in server.messages]}
                        messages=[by_id[f'<awards-outbox-{j.pk}@diversity-bridge.local>'] for j in jobs]
                        self.assertEqual(set(server.recipients),allowed)
                        self.assertEqual(set(server.senders),{'sender@example.test'})
                    for job,message in zip(jobs,messages):
                        with self.subTest(transport=transport,kind=job.kind):
                            self.assertEqual(str(message['To']),job.recipient)
                            self.assertEqual(str(message['From']),'sender@example.test')
                            self.assertEqual(str(message['Reply-To']),'reply@example.test')
                            self.assertIsNone(message['Cc']);self.assertIsNone(message['Bcc'])
                            self.assertEqual(str(message['Message-ID']),f'<awards-outbox-{job.pk}@diversity-bridge.local>')
                            body=message.get_content()
                            self.assertNotIn('PRIVATE DRAFT',body);self.assertNotIn('PRIVATE RESPONSE',body)
                            if job.kind not in {'nominee_invitation','reminder'}:self.assertNotIn('/nominee/',body)
                            if job.kind.startswith('organiser_'):self.assertEqual(job.recipient,alerts[job.kind])
                            elif job.kind in {'nominator_receipt','decline_note','overdue_note'}:self.assertEqual(job.recipient,'nominator@example.test')
                            elif job.kind=='festival_receipt':self.assertEqual(job.recipient,'group@example.test')
                            else:self.assertEqual(job.recipient,'nominee@example.test')
                            if job.kind=='response_receipt':self.assertIn(self.edition.judging_timing,body)
                            if job.kind=='finalist_news':self.assertIn(self.edition.festival_showcase_details,body)
                            if job.kind=='decline_note':self.assertIn('do not share a reason',body)
                    self.assertEqual(services.process_outbox(),0)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)

    def test_finalist_email_requests_photo_without_inventing_arrangements(self):
        from awards.models import NomineeResponse
        entry=self.entry()
        NomineeResponse.objects.create(nomination=entry, completed_at=timezone.now())
        entry.status='shortlisted';entry.save(update_fields=['status'])
        services.transition_status(entry,'finalist')
        body=self.body(Outbox.objects.get(nomination=entry,kind='finalist_news'))
        self.assertIn('photo',body)
        self.assertIn('reply',body)
        self.assertIn('private',body)
        self.assertIn('still to be confirmed',body)
        self.assertNotIn('/nominee/',body)

    def test_nomination_receipt_explains_contact_and_judged_entry_gate(self):
        entry=self.entry()
        job=Outbox.objects.get(nomination=entry, kind='nominator_receipt')
        body=self.body(job)
        self.assertIn('contact the nominee', body)
        self.assertIn('complete their own form', body)
        self.assertIn('judged entry', body)
        self.assertIn('not confirmation of delivery', body)
        self.assertNotIn('/nominee/', body)
        self.assertNotIn('private_url', job.context)

    def test_invitation_explains_awards_next_steps_and_polite_decline(self):
        entry=self.entry()
        job=Outbox.objects.get(nomination=entry, kind='nominee_invitation')
        body=self.body(job)
        self.assertIn('across Scotland', body)
        self.assertIn('racial equity, inclusion, representation and community wellbeing', body)
        self.assertIn('To be considered', body)
        self.assertIn('save your answers and come back', body)
        self.assertIn('Complete my nominee form', body)
        self.assertIn("let the nominator know politely", body)
        self.assertIn('Diversity Bridge, Aberdeen', body)
        self.assertIn('bridgebuilders@diversitybridge.org.uk', body)
        self.assertIn(job.context['private_url'], body)
        self.assertIn(self.edition.response_deadline.isoformat(), body)
        self.assertIn(self.category.name, body)
        self.assertNotIn(entry.nominator_name, body)
        self.assertNotIn(entry.nominator_email, body)
        self.assertIn('Do not forward this link', body)
        self.assertIn('privacy notice', body)


class EmailStockUpgradeTests(TransactionTestCase):
    def test_upgrade_changes_exact_stock_only_and_reseed_preserves_cms_edits(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        from django.core.management import call_command
        from awards.mailing import DEFAULT_EMAILS
        old=[('awards', '0019_editor_public_contact')]
        latest=MigrationExecutor(connection).loader.graph.leaf_nodes('awards')
        stock={
            'finalist_news': ('Private finalist news — {site_name}', 'Hello {nominee_name}. You are a finalist in {category}. This is private news before the public announcement. {festival_showcase_details} Organisers will contact you with confirmed arrangements; no dates are implied by this message.'),
            'nominee_invitation': ('You have been nominated — {site_name}', 'Hello {nominee_name}, you have been nominated for {category}. {nominator_attribution} Your data is used only to administer the awards. Read the privacy notice on the site. This private link lets you save, complete or decline: {private_url} . Deadline: {deadline}. Do not forward this link.'),
            'nominator_receipt': ('Nomination saved — {site_name}', 'Thank you. Nomination {reference} for {nominee_name} in {category} has been saved. An invitation is queued separately; this is not confirmation of delivery.'),
        }
        try:
            for variant in ('stock', 'custom_subject', 'custom_body', 'inactive_stock'):
                MigrationExecutor(connection).migrate(old)
                for key,(subject,body) in stock.items():
                    EmailTemplate.objects.update_or_create(key=key, defaults={'subject':subject+' Custom' if variant=='custom_subject' else subject, 'body':body+' Custom' if variant=='custom_body' else body, 'active':variant!='inactive_stock'})
                before={t.key:(t.subject,t.body,t.active) for t in EmailTemplate.objects.filter(key__in=stock)}
                MigrationExecutor(connection).migrate(latest)
                for key in stock:
                    t=EmailTemplate.objects.get(key=key)
                    if variant in {'stock','inactive_stock'}:
                        self.assertEqual((t.subject,t.body),DEFAULT_EMAILS[key])
                        self.assertEqual(t.active,variant!='inactive_stock')
                    else:
                        self.assertEqual((t.subject,t.body,t.active),before[key])
                persisted={t.key:(t.subject,t.body,t.active) for t in EmailTemplate.objects.all()}
                call_command('seed_content',verbosity=0)
                call_command('seed_content',verbosity=0)
                for key,value in persisted.items():
                    t=EmailTemplate.objects.get(key=key)
                    self.assertEqual((t.subject,t.body,t.active),value)
        finally:
            MigrationExecutor(connection).migrate(latest)
