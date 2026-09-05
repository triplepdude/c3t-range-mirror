# Isolated CI worker

Gitea commit statuses are produced by a host-side controller. It tests PR heads and the
merged `main` commit independently. Only the root controller holds Gitea credentials;
the guest can neither publish an approval nor access the live range Docker daemon.

The worker uses 2 vCPU, 4 GiB RAM and a 40 GiB sparse disk. This adds 40 GiB to the
design's 371 GiB ceiling (411 GiB against 501 GiB), leaving about 90 GiB, above the
15% disk guard. Provisioning requires 8 GiB currently available RAM and 60 GiB free
disk. Golden-image preparation can temporarily need additional space; check `df`
before importing. These are allocation estimates, not measured load-test results.

1. Obtain the official [Ubuntu Jammy cloud image](https://cloud-images.ubuntu.com/jammy/current/)
   and verify its published SHA-256. Place the standalone qcow2 outside the repository.
2. Run `sudo /opt/c3t/deploy/ci/provision.sh /absolute/path/to/image.qcow2 SHA256`.
   Add `/srv/c3t/golden` as the optional third argument to preload verified VM goldens
   into the sealed CI base. Provision this base after preparing those images.
   This installs tools in the guest, shuts it down and seals a reusable base. The
   existing libvirt `default` network is used without changing its network definition.
3. Populate `/etc/c3t/ci-images.lock` with operator-approved `image@sha256:...` references
   and pull/load those images deliberately. No registry reference is chosen by a PR.
   A candidate's `ci/images.lock` must be a subset. An empty file supports exercises
   that use only the existing Kali workspace.
4. Enable `c3t-ci.timer`. The broker runs every two minutes. Read `journalctl -u c3t-ci`
   and `/srv/c3t/ci/jobs/c3t-exercises/<sha>/worker.log` for failures.

Each job creates a fresh overlay from the sealed image and applies `c3t-ci` libvirt
filtering before it boots. The guest gets DHCP/ARP and host-initiated SSH only, including
reply traffic. It cannot initiate connections to the campus network, Gitea, the API,
or the public internet. Approved images and the trusted validation harness arrive over
host-initiated SSH. The filter references the design's existing default-network gateway
`192.168.122.1`; provisioning must stop if that gateway has been changed locally.

The harness requires `ci/solve.sh` for each exercise and `ci/break.sh` for exercises with
automated checkers. It runs those scripts in an unprivileged workspace and checks that
known-good work passes and deliberately broken work fails. Manual tasks remain human
judgements. No real cadet identities or production flag secret are supplied.

Built target images must use the `c3t-exercise/` namespace. Imported targets use immutable
digest references. CI exports the tested images, their IDs and an archive checksum.
Production deployment loads those exact images; it does not rebuild Dockerfiles or pull
mutable tags after approval. Exercise files are copied into immutable staged directories.

VM exercises additionally require a compatible prepared golden image inside the disposable
worker and nested KVM. The base image and the worker's golden-image inventory are operator
inputs. The harness fails rather than substituting another target when one is absent.
To add those images, prepare a new sealed CI base containing their verified copies under
`/srv/c3t/golden/` before enabling VM exercise CI. Never alter an active job overlay.

If a job is interrupted, inspect `c3t-ci` and `/srv/c3t/ci/job.qcow2` before removing the
orphaned, script-owned overlay. `provision.sh` refuses to replace an existing base. A
new platform harness or repaired base can be retested using:

```sh
sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/ci_controller.py --force
```

Full Docker/libvirt, network-capture and 25-user latency acceptance tests must be run on
the actual Linux host. The unit tests cover boundaries and concurrency, not hardware timing.

Network-filter reference: [libvirt network filters](https://www.libvirt.org/formatnwfilter.html).
