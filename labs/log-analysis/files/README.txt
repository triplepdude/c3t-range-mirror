DUNMARROW COLD STORAGE - incident 2027-003 - logs as collected

Two machines, five files, one day. Everything here is read-only. Write your notes and
anything you build in your home directory.

  web/access.log           web01     the web server's access log (nginx, combined format)
  linux/auth.log           web01     sshd, sudo and PAM, as rsyslog wrote them
  linux/syslog             web01     everything else rsyslog wrote: cron, systemd, the firewall
  windows/security.jsonl   DM-FS01   the Security event log, one JSON event to a line
  windows/sysmon.jsonl     DM-FS01   the Sysmon log, the same way

THE MACHINES

  web01     10.20.4.15    the public web site, www.dunmarrow.example.
                          Web and ssh are both reachable from the internet.
  DM-FS01   10.20.8.21    the file server, in the DUNMARROW domain.
                          RDP is reachable from the internet, for a vendor.

  10.20.1.0/24   IT: admin desks, the build server (.40), the uptime monitor (.9)
  10.20.2.0/24   office desks
  10.20.8.0/24   servers: the domain controller (.2), the update server (.5)
  Anything that is not 10.x is the internet.

THE CLOCKS

  web01 keeps US Eastern time, which in January is five hours behind UTC (UTC-5).
      access.log prints the offset in every stamp     [08/Jan/2027:14:03:59 -0500]
      auth.log and syslog print no year and no zone   Jan  8 14:03:59
      It is the same clock in all three. The year is 2027.

  DM-FS01 logs in UTC.
      TimeCreated ends in Z                           2027-01-08T19:03:59.123456Z
      Sysmon also has UtcTime inside EventData        2027-01-08 19:03:59.123

  The four stamps above are the same moment.

THE WINDOW

  Every file covers the same 24 hours: Friday 8 January 2027 from 00:00 to 24:00 on
  web01's clock, which is 05:00 UTC on the 8th to 05:00 UTC on the 9th.

THE JSON

  One event to a line. The top of each has EventID, TimeCreated, Computer, Channel,
  Provider and EventRecordID; EventData holds the fields that event carries, under the
  names Windows gives them. Numbers are numbers and everything else is a string, so
  look at one event before you filter on a field:

      head -1 windows/security.jsonl | jq .

None of this is real. The company, the people and the host names are invented for
training, and the outside addresses are from the blocks reserved for documentation.
