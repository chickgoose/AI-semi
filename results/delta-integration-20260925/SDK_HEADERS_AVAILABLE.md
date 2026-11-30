# Manufacturer SDK headers acquired

The competition ZIP lacks headers. Official manufacturer repository documents
package installation at https://nrvcorp.github.io/docs/software/installation/ .
Root downloaded (NOT installed) libdelta-sdk 1.2.2 for Ubuntu22.04.
SHA256 42a1948a395dddb7292c2ea9983b0fbd88b30a88bafcb16863b4b65aac24bc97
matches manufacturer Packages metadata. This is a DIFFERENT version from the
competition ZIP. Never silently mix headers/library versions.

Extracted root:
/home/chickgoose/projects/a1/results/delta-integration-20260925/tools/nrv-sdk122
Headers: usr/include/delta/*.hpp
Examples: usr/share/delta/examples/*.cpp
Libraries: usr/lib/x86_64-linux-gnu/*.so

Important header facts: ClassicEvent polarity is 0=ON, 1=OFF; timestamp uint32
microseconds since stream start. CompactEvent stores no per-event timestamp;
CompactEventList has frameTimestamp. These are API semantics, not proof of
physical event-time precision or of actual file mode. Root will attempt
isolated exact-version runtime dependencies to use the official API headlessly.
