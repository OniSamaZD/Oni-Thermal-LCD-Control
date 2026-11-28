# Security policy

## Supported versions

Only the latest published release receives security fixes. Pre-release / candidate builds are for testing.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
*Report a vulnerability* (private security advisory) on this repository instead. Include:

- the ONI version (Settings → About, or the release file name) and Windows version,
- the display model and USB VID:PID if hardware is involved,
- reproduction steps and the impact you observed.

You should receive an acknowledgement within 7 days. Please allow time for a fix
before public disclosure.

## Scope and design notes

- ONI talks only to reviewed Thermalright display definitions (USB VID:PID allow-list,
  exact transport and frame validation). Unknown devices stay fail-closed; never
  bypass these gates to "make a device work".
- ONI does not open network listeners, does not collect telemetry and does not
  require administrator rights. Sensor data is read locally.
- Release binaries are currently **unsigned**. Verify downloads against the
  `SHA256SUMS.txt` published with each release.
- Never attach logs, captures, profiles or diagnostics that contain personal paths
  or hardware serial numbers to a public issue.
