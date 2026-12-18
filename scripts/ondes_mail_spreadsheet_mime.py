"""Spreadsheet MIME fixture path, with mandatory sandbox worker.

The ordinary collector, document types, receipt lifecycle and Publisher
are unchanged. No injected parser, host fallback or durable writes.
Only aggregate results leave this boundary. A worker pass is not
authentication or publication approval.
"""
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_worker as protocol


def analyze(source,app,key,*,uid,purpose):
    base={"classification":"quarantined","quarantineReason":None,
          "attachmentsDetected":0,"attachmentsAnalyzed":0,"spreadsheetCandidates":0,
          "spreadsheetChanges":0,"fieldProofs":0,"mutationAllowed":False,
          "receiptVerified":False,"productionWrites":0,**pipeline.FLAGS}
    try:
        if (type(source) is not fixture.FixtureSource or app not in collector.ACCOUNTS or
                type(key) is not bytes or len(key)<32 or type(uid) is not int or
                not 0<uid<=collector.MAX_UID or purpose not in protocol.PURPOSES):
            return {**base,"quarantineReason":"invalid_context"}
        raw=source.read(uid)
        kind,data=proof.attachment(raw)
        mode="spreadsheet:"+kind+":"+app+":"+purpose
        # The only worker boundary; never call a spreadsheet reader on host.
        output=documents.sandbox_output(mode,data)
        report=protocol.validate(output,mode,data)
        if source.read(uid)!=raw:
            return {**base,"quarantineReason":"spreadsheet_fixture_changed"}
        if report["status"]!="review":
            return {**base,"quarantineReason":report["reason"]}
        return {**base,"classification":"private_review","attachmentsDetected":1,
                "attachmentsAnalyzed":1,
                "spreadsheetCandidates":report["claims"] if purpose=="discovery" else 0,
                "spreadsheetChanges":report["claims"] if purpose=="changes" else 0,
                "fieldProofs":report["fieldProofs"]}
    except Exception:
        return {**base,"quarantineReason":"spreadsheet_worker_held"}
