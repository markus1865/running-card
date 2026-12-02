# Security Policy

## Supported versions

The `main` branch receives security fixes. Use the newest commit.

## Report a vulnerability

1. Do not open a public issue.
2. Use GitHub private vulnerability reporting:
   https://github.com/markus1865/running-card/security/advisories/new
3. Include the affected input type, the steps to reproduce, and the impact.
4. Expect a reply within 7 days.
5. Do not publish the details before a fix is available.

## Scope

This repository holds a Python command-line tool. The tool reads a GPX, FIT, or
TCX file and writes a PNG or SVG file. A report is in scope when it shows code
execution from a crafted input file, path traversal, unsafe temporary file use,
or a leaked secret.
