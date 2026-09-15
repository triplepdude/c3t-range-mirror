"""The protocol section-capture-box speaks on the wire, defined once.

The live broadcast and the saved capture served at /captures/ have to say the same thing.
A cadet who sniffs the segment and a cadet who opens the file in Wireshark are meant to
reach the same credential, so the message lives here and both of them build it from this
module. Two copies of a protocol drift, and a drift here is one of those cadets working a
drill that cannot be finished.

Nothing in the message is encrypted. That is the point of the box: a backup agent that
announces itself to the whole broadcast domain, carrying HTTP Basic credentials in the
announcement, is a pattern cadets will meet on real networks, and anyone on the segment
can read it.
"""

ACCOUNT = 'svc_capture'
# base64 of svc_capture:Br1dge-Relay-2026, which is also what the collector puts in an
# Authorization header. Recovering this off the wire is therefore enough to replay it -
# base64 is an encoding, and a cadet who decodes it has the password itself.
CREDENTIAL = 'c3ZjX2NhcHR1cmU6QnIxZGdlLVJlbGF5LTIwMjY='
NODE = 'collector-02'
PORT = 9930

# Five message forms in rotation. Only one of them carries the credential, so a cadet who
# captures two packets and stops has not finished the job, and the seq counter is there to
# show them how much of the conversation they missed.
MESSAGES = (
    'BKP/1 HELLO node={node} site=drill iface=eth0 agent=2.6 seq={seq}',
    'BKP/1 STAT queue=3 spool=118k last=transfer.log seq={seq}',
    'BKP/1 AUTH user={account} realm=collector auth=Basic {credential} seq={seq}',
    'BKP/1 PUSH path=/logs/fetch name=transfer.log bytes=8214 rc=200 seq={seq}',
    'BKP/1 STAT queue=0 spool=0k last=collector.log seq={seq}',
)


def datagram(seq):
    """One heartbeat payload, for sequence number seq."""
    template = MESSAGES[seq % len(MESSAGES)]
    line = template.format(node=NODE, account=ACCOUNT, credential=CREDENTIAL, seq=seq)
    return line.encode('ascii') + b'\n'
