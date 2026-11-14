LESSON = {
    "slug": "defensive-hardening",
    "topic": "Defensive & Hardening",
    "tagline": "Hold the box while a red team attacks it: know what you own, shrink it, watch it, and take it back.",
    "objectives": [
        "Inventory a host and baseline its users, services, and listening ports in the first ten minutes",
        "Reduce attack surface through service minimization, patching, and firewall policy",
        "Harden accounts and SSH, then turn on logging that actually captures an intrusion",
        "Detect and evict persistence, restore from backup, and write a usable incident report",
    ],
    "key_terms": [
        ("Attack surface", "Every service, port, account, and file an attacker could reach"),
        ("Baseline", "Known-good snapshot of users, ports, services, and file hashes"),
        ("Persistence", "Attacker's way back in after you kick them out: cron, key, service, task"),
        ("Least privilege", "Every account and service gets only the rights its job requires"),
        ("auditd", "Linux kernel audit daemon that logs syscalls and file access to rules"),
        ("Sysmon", "Sysinternals Windows agent logging process, network, and registry events"),
    ],
    "concepts": [
        {
            "title": "Inventory and Baseline First",
            "bullets": [
                "You cannot defend what you have not counted: hosts, accounts, services, and ports",
                "Baseline in the first ten minutes, before red team touches anything, or you cannot tell what changed",
                "Capture users, listening sockets, running services, scheduled jobs, and file hashes",
                "Save the baseline off the box; a copy stored only on the victim is worthless later",
            ],
            "code": [
                "ss -tulpn > /mnt/base/ports.txt",
                "systemctl list-units --type=service > svc.txt",
                "getent passwd > users.txt; sudo crontab -l",
                "sudo find /etc -type f -exec sha256sum {} + > etc.sha",
                "Get-Service | Export-Csv C:\\base\\svc.csv",
            ],
            "depth": "Baseline to a file you can diff, not to memory: the winning CCDC move is 'diff ports.txt' at minute 40, not enumerating again.",
            "callout": "Change every default and shared credential first. Red team usually starts with the ones you were handed.",
        },
        {
            "title": "Shrink the Surface: Services and Patches",
            "bullets": [
                "Every listening service is a door: if the scoring engine does not need it, turn it off",
                "Map each listening port to a process and to a business justification before you keep it",
                "Patch what you keep, prioritizing internet-facing and known-exploited software first",
                "Removing a package beats disabling it, but never break a scored service to look tidy",
            ],
            "code": [
                "ss -tulpn | grep LISTEN",
                "sudo systemctl disable --now telnet.socket",
                "sudo apt update && sudo apt upgrade -y",
                "sudo apt list --upgradable",
                "Get-HotFix | Sort-Object InstalledOn -Desc",
            ],
            "depth": "Order patching by CISA's Known Exploited Vulnerabilities list, not CVSS: a 7.5 with a public exploit outranks an unweaponized 9.8.",
            "callout": "Read the scoring requirements before disabling anything. Points lost to your own hardening still count against you.",
        },
        {
            "title": "Firewall: Default Deny Inbound",
            "bullets": [
                "Policy is simple: deny inbound by default, then allow only the ports you must serve",
                "ufw is the fast path on Ubuntu; iptables or nftables when you need precise rules",
                "Windows Firewall has three profiles, and a rule in the wrong profile does nothing",
                "Restrict management ports like SSH and RDP by source address, not just by password",
            ],
            "code": [
                "sudo ufw default deny incoming",
                "sudo ufw default allow outgoing",
                "sudo ufw allow from 10.0.0.0/24 to any port 22",
                "sudo ufw enable; sudo ufw status numbered",
                "netsh advfirewall set allprofiles state on",
                "Get-NetFirewallRule -Enabled True | ft Name,Direction",
            ],
            "depth": "Filter egress too: most C2 dies without outbound 443 to any host, so an egress rule is the cheapest way to kill a live beacon.",
            "callout": "Add your allow rule for SSH before you enable ufw. Locking yourself out of a scored box is a self-inflicted outage.",
            "video": {
                "id": "ZhMw53Ud2tY",
                "title": "ufw: Allow SSH, Then Enable",
                "channel": "NetworkChuck",
                "start": "16:52",
                "end": "18:43",
                "watch_for": [
                    "He allows his SSH port before he ever runs sudo ufw enable",
                    "ufw status reads inactive until enable, then lists that one port",
                    "He logs in from a second terminal to prove he is not locked out",
                ],
                "ask": "He allowed SSH first, then enabled ufw. What breaks if you run those two in the other order?",
            },
        },
        {
            "title": "Accounts, Passwords, and SSH",
            "bullets": [
                "Enumerate every account, disable the ones nobody claims, and check for UID 0 duplicates",
                "Rotate all passwords to long unique values and record them in one controlled place",
                "SSH: disable root login, disable password auth if keys are deployed, and limit users",
                "Check authorized_keys on every account: an attacker's key survives your password reset",
            ],
            "code": [
                "awk -F: '$3==0 {print $1}' /etc/passwd",
                "sudo passwd -l baduser; sudo usermod -s /sbin/nologin bad",
                "grep -E 'PermitRootLogin|Password' /etc/ssh/sshd_config",
                "sudo find /home /root -name authorized_keys -ls",
                "sudo systemctl restart ssh",
            ],
            "depth": "Rotation without clearing sessions and keys is theater: also pkill -KILL -u user, purge authorized_keys, and read /etc/sudoers.d.",
            "callout": "A second UID 0 account is a backdoor, not a config error. Anything but root with UID 0 is an incident.",
            "video": [
                {
                    "id": "ZhMw53Ud2tY",
                    "title": "Your Key Lands in authorized_keys",
                    "channel": "NetworkChuck",
                    "start": "10:06",
                    "end": "11:41",
                    "watch_for": [
                        "scp copies id_rsa.pub to ~/.ssh/authorized_keys on the server",
                        "He calls it the last time he will ever type that password",
                        "The next ssh login never prompts for a password at all",
                    ],
                    "ask": "Who owns authorized_keys, and why does resetting that account's password not touch it?",
                },
                {
                    "id": "ZhMw53Ud2tY",
                    "title": "Root Login Off, Passwords Off",
                    "channel": "NetworkChuck",
                    "start": "13:42",
                    "end": "14:49",
                    "watch_for": [
                        "PermitRootLogin yes becomes no in sshd_config",
                        "PasswordAuthentication yes becomes no, so a key is required",
                        "He warns you may have locked yourself out before you test",
                    ],
                    "ask": "What do you check before restarting sshd so this change cannot lock you off a scored box?",
                },
            ],
        },
        {
            "title": "Logging: See the Attack Happen",
            "bullets": [
                "Logs you never read are storage; decide up front which three log sources you will watch",
                "Linux: auth.log or secure for logins, journalctl for services, auditd for file and exec events",
                "Windows: Security log 4624/4625 logons, 4688 process creation, plus Sysmon for detail",
                "Ship logs off the host, because the first thing a competent attacker edits is your local log",
            ],
            "code": [
                "sudo tail -f /var/log/auth.log",
                "sudo auditctl -w /etc/passwd -p wa -k passwd_change",
                "sudo ausearch -k passwd_change -i",
                "journalctl -u ssh --since '10 min ago'",
                "Get-WinEvent -FilterHashtable @{LogName='Security';Id=4625}",
            ],
            "depth": "Turn on 4688 command-line auditing in Group Policy: without it, process events log the image path but not the args you need.",
            "callout": "Sysmon with a curated config (SwiftOnSecurity's is the usual starting point) far outperforms default Windows logging.",
        },
        {
            "title": "Persistence, Recovery, and the Report",
            "bullets": [
                "Assume they got in: hunt cron, systemd units, services, run keys, tasks, and SSH keys",
                "Evicting means removing the mechanism and the account or key that created it",
                "Backups are the only real undo: take one early, store it off the host, and test a restore",
                "Write the incident report as you go, with times, evidence, and what you actually changed",
            ],
            "code": [
                "sudo systemctl list-timers --all",
                "ls -la /etc/cron.* /var/spool/cron/crontabs/",
                "sudo find / -newermt '-2 hours' -type f 2>/dev/null",
                "Get-ScheduledTask | ? State -ne Disabled",
                "reg query HKLM\\Software\\Microsoft\\Windows"
                "\\CurrentVersion\\Run",
            ],
            "depth": "Persistence chains: a cron job recreates a systemd unit that re-adds an SSH key. Cut all three at once, then watch ten minutes.",
            "callout": "Report headings: what happened, when, how you know, what you did, what is still at risk. Five headings, no narrative.",
            "video": {
                "id": "tNJs8CFj_B8",
                "title": "Cron Persistence: Root Every Minute",
                "channel": "HackerSploit",
                "start": "46:36",
                "end": "49:19",
                "watch_for": [
                    "Five asterisks in the crontab line: every minute of every hour",
                    "He notes an admin reading the crontab sees where it calls home",
                    "The shell comes back as root about a minute after he saves",
                ],
                "ask": "You rotated every password. Why does this one cron line still hand them root a minute later?",
            },
        },
    ],
    "diagrams": [
        {
            "title": "Attacker path and where controls cut it",
            "kind": "flow",
            "nodes": [
                "Scan for service",
                "Exposed service",
                "Weak credential",
                "Shell on host",
                "Persistence",
            ],
            "edges": [
                "open port",
                "login prompt",
                "valid session",
                "cron + key",
            ],
            "caption": "Every hop needs the one before it, so a firewall, a patch, or a key kills the whole chain.",
            "notes": [
                "Default deny inbound removes the first hop, so nothing later in the chain can start.",
                "Logging does not stop a hop; it tells you which hop the red team already made.",
                "Clearing persistence last is what stops them re-entering after you close the door.",
            ],
        },
    ],
    "demo": {
        "title": "Ten-Minute Hardening of a Live Box",
        "setup": "An unhardened Ubuntu server with a scored web app, plus red team already probing from the range.",
        "steps": [
            "Baseline first: dump users, listening ports, services, and cron to files stored off-box",
            "Rotate every account password and kill existing sessions for rotated users",
            "Audit authorized_keys and sudoers.d, removing anything you cannot account for",
            "Apply default-deny ufw policy with explicit allows for the scored ports and your subnet",
            "Harden sshd, restart the service, and confirm from a second terminal before closing the first",
            "Disable unneeded services, then re-diff ports.txt to prove the surface actually shrank",
            "Tail auth.log while a teammate attempts a login and confirm you can see the attempt",
        ],
        "code": [
            "ss -tulpn > /root/base-ports.txt; getent passwd > users",
            "sudo find /home /root -name authorized_keys -ls",
            "sudo ufw default deny incoming && sudo ufw allow 80,443/tcp",
            "sudo ufw allow from 10.0.0.0/24 to any port 22 proto tcp",
            "sudo ufw enable && sudo ufw status numbered",
            "sudo sed -i 's/^#\\?PermitRootLogin.*/PermitRootLogin no/' \\",
            "  /etc/ssh/sshd_config && sudo systemctl restart ssh",
            "ss -tulpn | diff /root/base-ports.txt -",
        ],
    },
    "cheatsheet": [
        ("ss -tulpn", "List listening sockets with owning process"),
        ("systemctl list-units -t service", "Show every loaded service and its state"),
        ("awk -F: '$3==0' /etc/passwd", "Find every UID 0 account on the host"),
        ("sudo ufw default deny incoming", "Set default-deny inbound firewall policy"),
        ("sudo ufw status numbered", "Review and delete rules by number"),
        ("sudo auditctl -w FILE -p wa -k tag", "Audit writes and attribute changes to a file"),
        ("sudo ausearch -k tag -i", "Read audit events for one rule key"),
        ("sudo systemctl list-timers --all", "Find systemd timers used for persistence"),
        ("schtasks /query /fo LIST /v", "List Windows scheduled tasks in detail"),
        ("Get-WinEvent -LogName Security", "Read the Windows security event log"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it. This
    # box is graded on findings rather than on a foothold: the posture agent on 9100
    # publishes the host's own configuration, the work is naming what is wrong in it, and
    # the file read is only the proof that a finding is not theoretical. Every answer below
    # was measured against the pinned image, so a count or a value taken here stays true.
    # Port 22 is a banner and nothing else, and no drill ever spends the leaked credential
    # on a login. Eleven of the twelve are graded by the platform.
    "section_target": "hardening-box",
    "section_drills": {
        "black": [
            {
                "text": "The report says which rows it read live. Name the field listing the two it did not.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "One row it did not read is a lie. Read /etc/os-release off the box and name the real OS.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read the flag out of root's home through the agent's evidence endpoint and hand it in",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Take the cron row and the sudo row to your SL as findings: what each grants, and the fix.",
                "verify": "manual",
            },
            {
                "text": "Read the agent's undocumented endpoint. It masks by key name; name the credential it misses.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read the flag out of the evidence root the way the auditor does, and hand it in",
                "verify": "flag",
                "where": "evidence",
            },
        ],
        "grey": [
            {
                "text": "The agent's authentication list names a path its index never documents. Name that path.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "In the inventory's permissions table exactly one file is mode 0777. Give its full path.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "In the accounts table one service account still has an interactive shell. Name it.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "nmap the box, then read the agent's services section on 9100. How many TCP ports are open?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Ask the agent on 9100 for the ssh section of its inventory. What is PermitRootLogin set to?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read baseline.txt from port 80. Which control bars a reusable password for remote admin?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Hold the Box",
        "scenario": "Your section owns one Linux and one Windows host running scored services. Red team has had access for an unknown period and keeps attacking for the whole block. Service uptime is graded.",
        "tasks": [
            "Baseline both hosts to files stored off the box within the first ten minutes",
            "Rotate all credentials, disable unclaimed accounts, and remove unexplained SSH keys",
            "Apply default-deny inbound firewall policy without dropping a single scored service",
            "Enable logging you will actually watch, and demonstrate one detection working live",
            "Find and evict at least one persistence mechanism, including whatever recreates it",
            "Deliver an incident report and a diff proving your attack surface shrank",
        ],
        "deliverable": "Baseline files, before-and-after port diff, and a five-heading incident report per host, shown to your SL.",
        "stretch": "Automate your whole Linux checklist into one idempotent script and prove it runs twice with no side effects.",
    },
    "pitfalls": [
        "Hardening before baselining, so you can never prove what red team changed versus what you did.",
        "Enabling the firewall before allowing SSH, then losing the box and the service uptime points.",
        "Rotating passwords but leaving authorized_keys, sudoers.d entries, and live sessions intact.",
        "Turning on verbose logging nobody reads, instead of three sources someone actually watches.",
    ],
    "resources": [
        ("CIS Benchmarks", "cisecurity.org/cis-benchmarks"),
        ("CISA Known Exploited Vulns catalog", "cisa.gov/known-exploited-vulnerabilities-catalog"),
        ("TryHackMe: Linux System Hardening", "tryhackme.com + search: Linux System Hardening"),
        ("Sysmon and config guidance", "learn.microsoft.com + search: Sysmon"),
        ("auditd man page", "man 8 auditd; man 8 auditctl"),
    ],
    "checks": [
        ("Why baseline before hardening?", "Without a known-good snapshot you cannot tell attacker changes from yours."),
        ("What breaks if you enable ufw before allowing SSH?", "Default deny drops your own session and you lose access to the host."),
        ("Why is rotating a password alone not eviction?", "SSH keys, sudoers entries, and live sessions all survive the reset."),
    ],
}
