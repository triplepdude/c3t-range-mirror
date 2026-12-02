# Exercise authoring

Export the authoritative PE text from the platform source with make export. Copy the
appropriate out/range/exercises/<date-slug> directory into exercises/ here. These exports
start with draft: true and intentionally cannot deploy.

Supply and rehearse targets, verifiers, CI solve/break fixtures and offline/README.md plus
the assets needed to run without BFE-Server. Assign tier minimums on the cumulative
Red -> Grey -> Gold -> Black ladder. Higher sections include all lower minimums.
Everyone trains every discipline. THM paths are assignment labels.

Open a pull request. The local CI controller tests its exact head SHA in a disposable KVM
worker and reports c3t/exercise. Only the root controller holds the Gitea status credential.
Scripts and Dockerfiles receive no production credentials. The XO approves and merges.
The controller then tests the exact main commit again before deployment can use it.

List every prebuilt base/target image in the repository's ci/images.lock, one immutable
image@sha256:digest per line. The operator must first approve and load those exact images
on the host and list them in /etc/c3t/ci-images.lock. CI never pulls a PR-selected image
into production and Dockerfile builds have no network. Use a prepared approved base image
when lesson tools require package installation. A profile with no target can use an empty
ci/images.lock.

Do not add repository Actions workflows or an act_runner on the range host. They are not
part of the trust boundary. The host runs the installed platform validation harness,
independent of files in this repository. A changed checker cannot redefine passing CI.

Keep large artifacts outside git and reference paths with SHA-256 hashes. Pushes containing
new blobs larger than 10 MB fail. Keep the title, scenario, deliverable and stretch in step
with the practice deck, and at least one `tier: all` task; this checks both:
python export_lessons.py --verify /path/to/this/repository/exercises.

This repository is for things that run. A pull request here is tested by executing its
exact commit inside a disposable KVM guest, so write access to it is a real capability.
Section training plans are not exercises: three drills, a slide and a manually signed-off
Drill Board are text, and they belong in c3t-lessons, whose CI is a YAML parse.
