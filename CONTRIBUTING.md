# Contributing

Thanks for helping. Bug reports, Blender version reports and new tools are all welcome.

## Before you open a pull request

1. Run the local gate. The project does not use paid CI, so this is the check:

   ```bash
   scripts/check.sh                                   # fmt, clippy -D warnings, unit tests, policy and skills checks
   BLENDER_PATH=/path/to/blender scripts/check.sh --e2e   # drives real Blender, then loads the exports in three.js, Phaser and Bevy
   ```

   No Blender install? `pip install bpy==5.3.0` and set `BLENDER_PATH=tests/fake-blender.sh BPY_PYTHON=$(which python3)`. Fluid simulation needs the real Blender app.
2. Paste the summary lines of both runs into the pull request under **Verification**.
3. Use [Conventional Commits](https://www.conventionalcommits.org/) titles (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

## Adding a tool

- Give it a closed JSON schema with bounds in `src/tools_*.rs`, add it to a toolset, and implement it in the matching `addon/gpu_mcp_bridge/ops_*.py`. The bridge files are embedded in the binary, so rebuild after editing them.
- Validate every argument before changing the scene: there is no undo in background mode.
- Never add a tool that runs Python, shell commands, arbitrary operators or anything that reads or writes outside the workspace. `scripts/check.sh` fails on `exec`, `eval`, `compile`, network imports and non-loopback binds. See [SECURITY.md](SECURITY.md).
- Cover it in `tests/e2e.py`, including at least one call that must be refused.
- Prove what you say about it. A sentence with a number or a promise needs an entry in `tests/claims/<toolset>.json`: the claim, the test file, and the exact text of the line that checks it. Mark a new test file with `# proof: {exe} {ws}` (drives the server) or `# proof: in-blender`.
- Record it with `python3 scripts/proof.py run <test>`, then `python3 scripts/proof.py page`. Commit the records in `tests/proof/`. `scripts/check.sh` fails when a claim has no recorded run, a test changed after its run, or a page gives a number without a link to its proof. If you can't prove something, reword it to what you measured or leave it out.
- If a skill in `skills/` should use it, update the skill; `tests/skills_check.py` checks every example against the real schemas.

## Security problems

Please don't open a public issue. Use [private vulnerability reporting](https://github.com/prateekmulye/blender-gpu-mcp/security/advisories/new).

By contributing you agree that your work is licensed under GPL-3.0-or-later, like the rest of the project.

## Code of conduct

Everyone taking part follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
