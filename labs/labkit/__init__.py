"""What the labs' build.py files share. Today that is one thing: pcap.py, a packet writer.

Everything here is the standard library and nothing else, for two reasons. A lab's evidence
has to be rebuildable on any machine that has this repository, byte for byte, years after
the tool that first made it has moved on. And a lab's own box is built with no network on a
bare Python image, so anything it generates when a cadet starts it has only this to use.
"""
