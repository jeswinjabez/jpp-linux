"""The map of area 11: a mail server with mailboxes."""
from .spec_base import job, sub

MAIL = {
    "num": 11, "name": "Mail server",
    "items": "Mailboxes \u00b7 More addresses \u00b7 Spam \u00b7 What went in and out",
    "top": ["mailbox.add", "mailserver.status", "mailbox.password", "mailname.add", "mailflow.search"],
    "subs": [
        sub("Mailboxes", "All \u00b7 Add \u00b7 New password \u00b7 Away message", [
            job("mailbox.list", "All mailboxes", "And how full they are", 0, "show mailboxes", "list all mailboxes", "how full are the mailboxes"),
            job("mailbox.add", "Add a mailbox", "A new mail address", 1, "add a mailbox", "add mailbox {email}", "create a mailbox", "create mailbox {email}", "new mailbox for {email}", "new mail account"),
            job("mailbox.password", "New password for a mailbox", "", 1, "change the password of a mailbox", "new password for {email}", "change the password of {email}", "change password of mailbox {email}", "reset a mailbox password"),
            job("mailbox.away", "Away message", "Answers by itself: on or off", 1, "set an away message", "away message for {email}", "out of office message", "vacation message for {email}", "away message off", "stop the away message of {email}"),
            job("mailbox.size", "How big it may get", "", 1, "limit the size of a mailbox", "how big may a mailbox get", "change the size of mailbox {email}", "mailbox quota"),
            job("mailbox.lock", "Lock or unlock a mailbox", "It still gets mail", 1, "lock a mailbox", "unlock a mailbox", "lock mailbox {email}", "unlock mailbox {email}"),
            job("mailbox.remove", "Remove a mailbox", "", 1, "remove a mailbox", "delete mailbox {email}", "remove mailbox {email}", "delete a mail account"),
        ]),
        sub("More addresses", "All \u00b7 Another address \u00b7 Forward", [
            job("mailname.list", "All addresses", "And where their mail goes", 0, "show mail addresses", "show mail aliases", "show mail forwards", "where does mail go"),
            job("mailname.add", "Another address or forward", "Like info@ for a mailbox", 1, "add a mail address", "add a mail alias", "add mail address {email}", "forward mail", "forward mail for {email}", "send mail for {email} to somebody else"),
            job("mailname.remove", "Remove an address", "", 1, "remove a mail address", "remove mail address {email}", "remove a mail alias", "stop forwarding mail", "stop forwarding mail for {email}"),
            job("mailname.rest", "Mail to unknown addresses", "Back to the sender, or to a mailbox", 1, "what happens to mail for unknown addresses", "catch all address", "set a catch all mailbox"),
        ]),
        sub("Spam", "How strict \u00b7 Block or allow a sender", [
            job("spam.status", "What the filter found", "And your own lists", 0, "spam status", "how much spam came in", "show blocked senders"),
            job("spam.level", "How strict it is", "Careful, normal or strict", 1, "change the spam filter", "make the spam filter stricter", "how strict is the spam filter"),
            job("spam.block", "Block a sender", "An address or a whole domain", 1, "block a sender", "block mail from {email}", "block sender {email}", "block mail from {domain}"),
            job("spam.allow", "Always let a sender in", "", 1, "always allow a sender", "never treat {email} as spam", "always allow mail from {email}", "always allow mail from {domain}"),
            job("spam.forget", "Take a sender off the lists", "", 1, "unblock a sender", "unblock sender {email}", "take a sender off the lists"),
        ]),
        sub("In and out", "Sent and received \u00b7 What happened \u00b7 Waiting", [
            job("mailflow.log", "Sent and received", "The last mails", 0, "show sent and received mail", "mail log", "show the mail log", "which mails came in"),
            job("mailflow.search", "What happened to a mail", "Look for a sender or receiver", 0, "what happened to a mail", "where is the mail from {email}", "find mail from {email}", "did the mail to {email} arrive", "why did a mail not arrive"),
            job("mailflow.refused", "Refused and returned", "", 0, "show refused mail", "which mails came back", "show returned mail"),
            job("mailflow.senders", "Who sends the most", "The last 7 days", 0, "who sends the most mail", "who sent how many mails"),
            job("mailflow.drop", "Delete one waiting mail", "", 1, "delete one waiting mail", "delete a mail from the queue"),
        ]),
        sub("Mail server", "Set up \u00b7 Status \u00b7 DNS \u00b7 Certificate", [
            job("mailserver.status", "Status", "", 0, "mail server status", "is the mail server running", "show the mail server"),
            job("mailserver.setup", "Set up a mail server", "With the first mailbox", 1, "set up a mail server", "install a mail server", "make a mail server", "make this a mail server"),
            job("mailserver.dns", "What to enter at the domain", "And is it right?", 0, "mail dns settings", "what do i enter at the domain for mail", "check the mail dns", "show spf and dkim", "show dns records for mail"),
            job("mailserver.program", "Settings for phones", "And mail programs", 0, "mail settings for phones", "settings for outlook", "settings for a mail program", "imap settings"),
            job("mailserver.cert", "Certificate", "A free one, or one you have", 1, "mail server certificate", "https certificate for the mail server"),
            job("mailserver.relay", "Send through a provider", "When port 25 is blocked", 1, "send mail through a provider", "use a mail relay", "port 25 is blocked"),
            job("mailserver.domain", "Add a mail domain", "", 1, "add a mail domain", "add mail domain {domain}", "take mail for {domain}"),
            job("mailserver.undomain", "Remove a mail domain", "", 1, "remove a mail domain", "remove mail domain {domain}"),
        ], [
            job("webmail.setup", "Mail in the browser", "Roundcube", 1, "set up webmail", "install webmail", "install roundcube", "read mail in the browser"),
            job("mailserver.toggle", "Turn it on or off", "", 1, "turn on the mail server", "turn off the mail server", "stop the mail server", "start the mail server"),
            job("mailserver.remove", "Remove the mail server", "The mails can stay", 1, "remove the mail server", "uninstall the mail server", "delete the mail server"),
        ]),
    ],
    "more": [],
}
