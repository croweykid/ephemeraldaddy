# Windows source launcher smoke test

Use a disposable Windows 10/11 VM or local test checkout, not a production database.
Do not run a paid CI workflow for this checklist.

- Extract the full source into a writable path containing spaces (and ideally
  non-ASCII characters). Double-click Launch EphemeralDaddy.vbs in Explorer.
- On a machine without Python, verify the official download page opens only
  with consent. Cancel and verify no environment was created. Install Python
  3.11 x64 and retry without restarting Explorer.
- Approve setup. Verify status is visible, packages install into the local
  environment and the app opens without a persistent console window.
- Close the app. Launch again; verify no package install occurs and the startup
  log records application startup. Repeat offline with requirements unchanged.
- Remove the completion stamp and simulate a failed dependency download in a
  fresh environment; verify the error offers a readable log and leaves no
  successful stamp. Restore connectivity and retry.
- Change requirements.txt in a disposable checkout and verify setup is offered.
- Cancel the setup confirmation and verify the lock is removed and existing
  environment and chart data remain unchanged.
- With a broken venv folder, verify a new environment is created under an
  unused alternative name without removing the broken folder.
- During setup, launch a second copy; verify it does not install simultaneously.
- Confirm the Mac launcher and original Windows CMD launcher remain unchanged.
- Verify Windows Script Host policy restrictions are not bypassed.
