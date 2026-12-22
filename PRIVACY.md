# Privacy Information


Fulminate is designed to work locally and keep application information under the user's control.

**Fulminate does not automatically send application data to its maintainers.**

## Information and Storage

Depending on usage, the application may handle client details, portal credentials and sessions, GST records, downloads, reports, settings, browser data, and logs. These are stored locally by default, including in folders chosen by the user.

Local storage is not necessarily encrypted. Users should protect their devices, passwords, files, browser sessions, and backups. Their own synchronization, backup, or file-sharing tools may copy locally stored information elsewhere.

Use only authorized client accounts and records. Avoid shared/cloud-synced folders that could cause concurrent database access conflicts. Back up both configured storage and relevant application data before upgrading or resetting anything. Do not use this pre-alpha build for unattended handling of sensitive client data.

## Network Connections and Integrations

Requested workflows may communicate with government portals and other external services. Browser and system-component setup may also require network access.

Fulminate automatically checks public GitHub-hosted files for software updates, announcements, and upcoming calendar events when the corresponding functionality is enabled. These requests do not include client records, GST data, credentials, or application identifiers. GitHub may receive standard network information, including the requesting IP address.

## MCP and Connected AI Clients

### USE CAUTION! TURN OFF MODEL TRAINING!!!

Fulminate supports the Model Context Protocol (MCP), allowing compatible applications and AI assistants to interact with Fulminate through its available tools.

When MCP is enabled and connected, authorized clients may request information or perform supported operations. Depending on the tools used, responses may contain client information, GST records, notices, reports, downloaded files, or other application data.

**MCP clients operate independently of Fulminate.** If a connected client uses cloud-based AI services, information received from Fulminate may be transmitted to and processed by those providers under their respective privacy, security, and retention policies.

Users should connect only trusted MCP clients, review their permissions and privacy practices, and avoid exposing confidential information unnecessarily.

## Remote Access

### ⚠️Again, use caution!!!

When enabled and configured, remote access may transfer application information and files between authorized devices. Such transfers do not constitute automatic collection by Fulminate's maintainers.

No assertion is made that all application or third-party network activity has been audited.

## Retention and Deletion

Locally saved files, settings, downloads, logs, and browser profiles may remain after the application is closed or removed. Users can remove them using applicable application functions or their operating system, subject to their own retention requirements. Backups and synchronized copies may require separate deletion. The cleanup script is not fully tested. 

## Questions and Updates

This information may change as functionality changes. For privacy questions, contact the maintainers. Do not post credentials, personal records, session cookies, or other confidential information in public issues.
