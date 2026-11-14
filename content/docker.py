LESSON = {
    "slug": "docker",
    "topic": "Docker",
    "tagline": "Challenges ship as containers: run them, rebuild your lab in one command, and know why docker group is root.",
    "objectives": [
        "Explain the difference between an image, a container, and a Dockerfile",
        "Run, exec into, inspect, and clean up containers with port and volume mapping",
        "Write a Dockerfile and a compose file that rebuild a lab target from scratch",
        "Identify container misconfigurations that hand an attacker host root",
    ],
    "key_terms": [
        ("Image", "Read-only layered template a container is created from"),
        ("Container", "A running process tree isolated by namespaces and cgroups"),
        ("Dockerfile", "Text recipe of build steps that produces an image"),
        ("Layer", "One filesystem diff per build step, cached and stacked in the image"),
        ("Bind mount", "Host directory mapped into a container path with -v host:container"),
        ("Docker socket", "/var/run/docker.sock: full control of the daemon, which runs as root"),
    ],
    "concepts": [
        {
            "title": "Images vs containers vs VMs",
            "bullets": [
                "An image is a frozen filesystem plus a default command. It does not run",
                "A container is one running instance of an image, with a writable top layer",
                "One image, many containers. Delete a container and the image is untouched",
                "Not a VM: no guest kernel. Containers share the host kernel and are isolated by namespaces",
                "That is why they start in milliseconds and why a kernel exploit escapes them",
            ],
            "code": [
                "docker pull kalilinux/kali-rolling",
                "docker images",
                "docker run -it kalilinux/kali-rolling bash",
                "docker ps -a",
                "docker rm CONTAINER; docker rmi IMAGE",
            ],
            "depth": "The writable layer is overlayfs on the host: read a live container's files under /var/lib/docker/overlay2 with no docker exec.",
            "callout": "Containers are disposable. If you install tools inside one without a Dockerfile, it is gone on the next run.",
            "video": [
                {
                    "id": "Gjnup-PuquQ",
                    "title": "Docker in 100 Seconds",
                    "channel": "Fireship",
                    "start": "0:00",
                    "end": "1:51",
                    "watch_for": [
                        "VMs virtualize hardware; containers only virtualize the OS",
                        "Every container runs on one single shared kernel",
                        "Dockerfile builds an image; one image spins up many containers",
                    ],
                    "ask": "Containers share one kernel; VMs each run an OS. What does sharing buy you, and what does it risk?",
                },
                {
                    "id": "8fi7uSYlOdc",
                    "title": "Liz Rice: What a Container Can See",
                    "channel": "GOTO Conferences",
                    "start": "1:51",
                    "end": "4:11",
                    "watch_for": [
                        "The hostname inside is a random ID Docker assigned",
                        "Processes inside number from 1; the host shows much higher numbers",
                        "Her one-line definition: a namespace limits what a process can see",
                    ],
                    "ask": "Inside, the shell has a low PID; on the host, a high one. One process or two? Why?",
                },
            ],
        },
        {
            "title": "Running containers day to day",
            "bullets": [
                "docker run creates AND starts a new container; docker start resumes an old one",
                "-it gives you an interactive terminal, -d runs it detached in the background",
                "--rm deletes the container when it exits, which keeps your machine clean",
                "docker ps lists running, docker ps -a lists everything including exited",
                "docker exec -it NAME bash gets a shell inside an already-running container",
            ],
            "code": [
                "docker run -d --name web -p 8080:80 nginx",
                "docker ps",
                "docker logs -f web",
                "docker exec -it web bash",
                "docker stop web && docker rm web",
            ],
            "depth": "docker exec spawns a new process and misses the entrypoint's environment. Use -u 0 to get root when the image drops privileges.",
            "callout": "Challenge container dies instantly? docker logs NAME almost always tells you exactly why.",
        },
        {
            "title": "Ports, volumes, and networking",
            "bullets": [
                "-p 8080:80 maps host port 8080 to container port 80. Host side is always first",
                "Without -p nothing is reachable from outside; EXPOSE alone publishes nothing",
                "-v /host/path:/container/path shares a directory both ways, live",
                "Bridge is the default network: containers get private IPs and talk by name on a user network",
                "--network host removes network isolation entirely, so the container uses your NIC",
            ],
            "code": [
                "docker run -p 127.0.0.1:8080:80 nginx",
                "docker run -v \"$PWD/loot:/loot\" -it kali bash",
                "docker network create labnet",
                "docker run --network labnet --name db postgres",
                "docker inspect -f '{{.NetworkSettings.IPAddress}}' web",
            ],
            "depth": "Docker inserts iptables rules ahead of yours, so -p 8080:80 reaches the LAN even behind a ufw deny. Bind 127.0.0.1 explicitly.",
            "callout": "--network host is the fast fix for scanning and reverse shells from a container, and the fast way to expose your box.",
        },
        {
            "title": "Dockerfiles and building your own",
            "bullets": [
                "FROM picks a base image; RUN executes a build step; COPY brings files in",
                "WORKDIR sets the directory; EXPOSE documents a port; CMD is the default command",
                "Each instruction is a cached layer, so put the parts that change least at the top",
                "docker build -t name:tag . builds from the Dockerfile in the current directory",
                "A Dockerfile is documentation that runs: your lab becomes reproducible",
            ],
            "code": [
                "FROM debian:bookworm-slim",
                "RUN apt-get update && apt-get install -y nmap \\",
                "  && rm -rf /var/lib/apt/lists/*",
                "WORKDIR /work",
                "COPY scan.sh /work/",
                "CMD [\"bash\"]",
            ],
            "depth": "Deleting a secret in a later RUN does not remove it; the earlier layer keeps it, and docker history or dive pulls it back out.",
            "callout": "Combine apt-get update and install in one RUN, or layer caching serves you a stale package index.",
        },
        {
            "title": "Compose and repeatable labs",
            "bullets": [
                "One challenge is rarely one container: app, database, and proxy come together",
                "docker compose reads compose.yaml and brings the whole stack up at once",
                "Services reach each other by service name on an automatic private network",
                "docker compose up -d starts, down stops and removes, down -v also drops volumes",
                "This is how nearly every CTF and HTB-style challenge is distributed",
            ],
            "code": [
                "services:",
                "  web:",
                "    build: .",
                "    ports: [\"8080:80\"]",
                "  db:",
                "    image: postgres:16",
                "    environment: [POSTGRES_PASSWORD=lab]",
            ],
            "depth": "compose down -v is the reset button: it wipes volumes, so a challenge DB you poisoned returns clean with no rebuild.",
            "callout": "It is docker compose (v2 plugin) on current Kali, not docker-compose. Old tutorials will hand you the wrong command.",
        },
        {
            "title": "Container security: the two free wins",
            "bullets": [
                "The docker daemon runs as root, so anything that can talk to it is effectively root",
                "Membership in the docker group is root: mount the host disk into a container and read /etc/shadow",
                "An exposed /var/run/docker.sock inside a container is the same escape from inside",
                "--privileged, cap_add SYS_ADMIN, and host PID or network all weaken the boundary",
                "On any Linux target, always check id, /.dockerenv, and whether docker.sock is present",
            ],
            "code": [
                "id | grep -o docker",
                "ls -la /var/run/docker.sock; ls /.dockerenv",
                "docker run -v /:/mnt -it alpine chroot /mnt sh",
                "docker inspect -f '{{.HostConfig.Privileged}}' web",
            ],
            "depth": "Unprivileged is not contained: CAP_DAC_READ_SEARCH or a mounted host /proc is enough. Run capsh --print inside before assuming.",
            "callout": "Only run that -v /:/mnt escape on a box you are authorized to own. It is a full host compromise, not a demo trick.",
            "video": {
                "id": "MnUtHSpcdLQ",
                "title": "Docker Group to Host Root",
                "channel": "John Hammond",
                "start": "7:16",
                "end": "10:50",
                "watch_for": [
                    "docker run -v mounts the host's whole / into the container",
                    "Inside, he reads the host's real /etc/sudoers as root",
                    "He appends a NOPASSWD line, exits, and runs sudo bash",
                ],
                "ask": "No sudo rights, no password, only the docker group. Which lesson command spots that on a target?",
            },
        },
    ],
    "diagrams": [
        {
            "title": "Dockerfile to Running Container",
            "kind": "flow",
            "nodes": [
                "Dockerfile",
                "docker build",
                "image layers",
                "docker run",
                "container process",
            ],
            "edges": [
                "build steps",
                "cached diffs",
                "read-only fs",
                "new namespaces",
            ],
            "caption": "The image is a stack of frozen diffs; run adds one writable layer and a set of namespaces.",
            "notes": [
                "Change one Dockerfile line and every layer after it rebuilds; put the steps that change last.",
                "Deleting a file in a later layer only hides it; secrets stay recoverable in earlier layers.",
            ],
        },
        {
            "title": "What Actually Isolates a Container",
            "kind": "stack",
            "nodes": [
                "One shared host kernel",
                "Namespaces: pid, net, mnt",
                "cgroups: cpu and memory caps",
                "Image layers, read-only",
                "Your process, sure it is root",
            ],
            "caption": "A container is a normal host process wearing blinders; there is no second kernel underneath.",
            "notes": [
                "Kernel bugs, --privileged, and a mounted docker.sock all reach past the blinders to host root.",
                "Membership in the docker group is root equivalence: you can mount / into a container you start.",
            ],
        },
    ],
    "demo": {
        "title": "Stand up a lab target and escape it",
        "setup": "Kali with docker installed, an empty lab directory, and a two-service compose file built live",
        "steps": [
            "Run nginx detached with -p 8080:80 and hit it from the host browser",
            "Break it on purpose, then read docker logs to diagnose instead of guessing",
            "docker exec into it, install nothing, and show the change vanishes on rm and re-run",
            "Write a five-line Dockerfile that bakes the tool in, build it, and prove it persists",
            "Add a compose.yaml with web plus db and bring both up with one command",
            "Show docker compose down -v resetting a poisoned database to clean state",
            "Demonstrate the docker group escape reading /etc/shadow from a mounted host root",
        ],
        "code": [
            "docker run -d --name web -p 8080:80 nginx",
            "curl -I http://127.0.0.1:8080",
            "docker logs web | tail",
            "docker build -t lab:1 . && docker run --rm -it lab:1",
            "docker compose up -d && docker compose ps",
            "docker compose down -v",
        ],
    },
    "cheatsheet": [
        ("docker run -it --rm IMG bash", "One-off interactive container, auto-deleted"),
        ("docker run -d -p 8080:80 IMG", "Detached, host 8080 to container 80"),
        ("docker ps -a", "List all containers, running and exited"),
        ("docker logs -f NAME", "Follow a container's stdout and stderr"),
        ("docker exec -it NAME bash", "Shell into an already-running container"),
        ("docker build -t name:tag .", "Build an image from ./Dockerfile"),
        ("docker inspect NAME", "Full JSON: IP, mounts, caps, env, entrypoint"),
        ("docker compose up -d", "Start every service in compose.yaml"),
        ("docker compose down -v", "Stop the stack and delete its volumes"),
        ("docker system prune -af", "Reclaim disk: remove unused images and data"),
    ],
    # No section_target: no catalogue box teaches containers, and forcing one would teach
    # the wrong thing. These run on the cadet's own workspace, which IS a container - so
    # every graded answer is a Docker runtime default or a kernel interface (overlay root,
    # the marker file, PID 1, the bridge gateway, the embedded resolver, the ro /sys and
    # the masked /proc), measured once in a c3t-workspace container and true in the next
    # one. Nothing here counts packages, SUID files or sizes out of the rolling image.
    # The workspace ships no docker CLI, so the two manual drills are authoring work a
    # Section Leader judges rather than daemon work the section could not run.
    "section_drills": {
        "black": [
            {
                "text": "Audit your own container: which mount option on /sys shuts the cgroup release_agent escape?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "stat /proc/kcore in here. What size does Docker's masked-path mount leave it at?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Write a Dockerfile that buries a secret in an early layer and show how docker history gets it",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "Run ip route in the workspace. What is the last octet of the bridge gateway Docker gave you?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Docker runs an embedded DNS for user bridges. What address does your workspace reach it on?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Write compose.yaml for a two-service lab and defend line by line which port you publish",
                "verify": "manual",
            },
        ],
        "grey": [
            {
                "text": "Read the mount options on / with findmnt. Which option lists the layers that came from the image?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Same mount line: which option names the single writable layer your own changes land in?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "findmnt shows three /etc files that do not live in the image layers. Name the one that sets DNS.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Run findmnt -no FSTYPE / in your workspace. Name the filesystem a container root is built on.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "List / with ls -a and name the hidden marker file Docker drops into every container it starts",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run ps -e in your workspace. What PID does the process Docker started the container with hold?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: build the team lab in a box",
        "scenario": "Your section needs a target any cadet can stand up in one command and reset between attempts. Build it with a Dockerfile and a compose file, then audit your own stack for misconfigurations.",
        "tasks": [
            "Run nginx with -p 8080:80 and prove from the host that you can reach it with curl",
            "Write a Dockerfile from debian:bookworm-slim that installs one tool and sets CMD to bash",
            "Build it, run it with a bind mount of ./loot, and write a file that survives docker rm",
            "Write compose.yaml with your image plus a database, on a user network, and bring it up detached",
            "Prove down -v resets state, and that the DB is NOT reachable from outside the compose network",
            "Audit the stack: check Privileged, mounted socket, and capabilities, then harden and retest",
        ],
        "deliverable": "Show your SL a one-command up, a working service, a clean down -v reset, and your audit findings",
        "stretch": "Cut image size with a multi-stage build, then verify no secret survives in any layer via docker history",
    },
    "pitfalls": [
        "Reversing -p: host port is always first, so -p 80:8080 is not the same as -p 8080:80",
        "Installing tools inside a running container instead of the Dockerfile, then losing all of it",
        "Assuming ufw protects you: docker's iptables rules run first and publish the port anyway",
        "Treating a container as a security boundary. docker group, socket, or --privileged is host root",
    ],
    "resources": [
        ("Docker official documentation", "docs.docker.com"),
        ("Dockerfile reference", "docs.docker.com/reference/dockerfile/"),
        ("TryHackMe: Intro to Docker", "tryhackme.com + search: Intro to Docker"),
        ("HTB Academy: Docker fundamentals", "academy.hackthebox.com + search: Docker"),
        ("OWASP Docker Security Cheat Sheet", "cheatsheetseries.owasp.org + search: Docker Security"),
    ],
    "checks": [
        ("What is the difference between an image and a container in one sentence?", "An image is the read-only template; a container is one running instance of it"),
        ("Why is a user in the docker group effectively root on the host?", "They can mount host / into a container and read or write anything as root"),
        ("Which side of -p 8080:80 is the host, and what happens without -p?", "Host is first; without -p the port is unreachable from outside"),
    ],
}
