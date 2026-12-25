# Render a studio publish with Flamenco

This pilot pairs Blender 5.3.0 with Flamenco 3.9.3 and its built-in **Simple Blender Render** job. The MCP server prepares the versioned Blender files. Flamenco runs and retries render work.

## Stage and submit

1. Verify the shot publish and its pinned assets. Use the exact shot revision listed in `publish.json`. Give workers a read-only copy of the complete `studio/` tree at a shared path, including `assets/`, `shots/`, and their version directories. Relative library links depend on that layout. Open the staged shot in Blender with auto-run disabled, and check the camera and all linked libraries before submission.
2. Set up Manager and Worker on a trusted test network. Set Manager's [shared storage path](https://flamenco.blender.org/usage/shared-storage/) to the worker-visible root, disable Shaman for this pilot, and point its `blender` variable at the worker's Blender 5.3.0 executable. Configure safe Blender arguments such as `-b -Y` to run in background with auto-run disabled. Use [Flamenco's setup and add-on instructions](https://flamenco.blender.org/usage/quickstart/).
3. Submit the exact published `shot.blend` from shared storage. Choose **Simple Blender Render** and a numbered image sequence. Allocate a new writable output directory per shot revision and render specification, outside the read-only publish tree. Keep that directory for retries of the same job. Pin the scene, frame range, engine, device, resolution, and format in the submission record. Keep EXR as the source of truth when preview generation is unavailable.
4. Save the published shot and dependency hashes before submission. Save a frame count, decoded output checks, and the same publish and dependency hashes afterward. Confirm the rendered frames directly, even when the scheduler reports the job complete.

## Recover an interrupted job

In Manager, inspect the failed task and its Blender log. Decode the existing output images and record their hashes. The built-in job skips existing files, so quarantine any truncated or invalid frame from the output directory before retry. Reuse only the same revision, render configuration, frame range, and output path.

When the **job** is failed, select the failed job and use **Requeue**. Manager retries its unfinished tasks and leaves completed tasks completed. Requeueing only a task can leave its failed parent job parked. Avoid requeueing an already completed job, which queues every task again. [Flamenco job and task statuses](https://flamenco.blender.org/usage/jobs-tasks-commands/) · [Simple Blender Render](https://flamenco.blender.org/usage/job-types/builtin/)

After retry, check the exact expected frame set, decode every frame, and compare earlier frame hashes and publish hashes against their recorded values. For supervisor acceptance, also check that the completed task's identity and status stayed fixed and the Worker log shows one execution for that task. Manager can refresh its update timestamp while recalculating progress.

## Exercise the recovery path

Use a disposable Manager, Worker, shared directory, published shot, and output path. Submit frames 1–6 in chunks of three. After the first chunk completes and frame 4 is written, interrupt only the Blender child executing the second chunk before frame 5 is written. Confirm Manager reports the interruption, frames 1–4 decode, and frames 5–6 are absent. Requeue the failed job and verify that frame 4 is skipped during the retry, the first chunk stays completed, and all six frames decode. Frame and publish hashes recorded before retry must match afterward.

## Recover from Worker or Manager loss

Use the same published tree and render output on every host. If mount paths differ, configure a Flamenco **two-way** variable for the share root, with the actual path on each platform. Apply it to both the source and output paths. Before sending a job, verify both hosts can open the shot and resolve its pinned library. Test cross-host reads and writes outside the publish tree. Confirm retained outputs by opening their expected filenames from the replacement host. A cached directory listing can lag behind reads of specific files. Keep the publish directory read-only for workers. Keep Manager's database and local storage on persistent storage local to Manager. Keep the database directory intact across restarts. [Flamenco variables](https://flamenco.blender.org/usage/variables/multi-platform/) · [Shared storage](https://flamenco.blender.org/usage/shared-storage/)

- **Worker and its Blender process are gone.** Keep the job active and leave a healthy replacement Worker online. Let Manager detect the loss and requeue the missing Worker’s active tasks. In Flamenco 3.9.3 the timeout checker starts after a five-minute startup grace and checks at one-minute intervals. For automatic Worker-loss requeue, give the worker timeout enough margin to be detected on an earlier scan than the task timeout. Manager checks task timeouts first and handles them differently. Before manually retrying, confirm the previous renderer has stopped and decode retained EXRs. A Worker that only lost its connection to Manager may still be writing to shared storage. If you can't confirm that it stopped, don't wait for the automatic requeue and [fence it](#fence-a-worker-that-is-cut-off-from-manager) first. [Timeout configuration](https://flamenco.blender.org/usage/manager-configuration/)
- **Manager is gone and the Worker still has an active task.** Leave that Worker running and keep its local state. Restore Manager at the same endpoint with its existing database and local storage. Give the Worker time to flush its queued task updates. Check whether the original task completes after reconnection before requeueing. Manager can offer the same task again before the buffered completion reaches it. Keep the same output path and no-overwrite settings so a repeated launch skips retained frames. Wait for the job to settle and confirm what actually ran in the Worker logs. Task reassignment can cause stale updates to be discarded. [Worker state](https://flamenco.blender.org/usage/worker-configuration/)

For either incident, compare the hashes of the completed EXRs and the published shot and asset files before and after recovery. Check task IDs and actual Worker launches to tell a retried task from a status refresh. Decode the full expected numbered frame range before delivery. On macOS SMB shares, AppleDouble sidecars such as `._000005.exr` can appear alongside the frames. Exclude them from the image sequence.

## Fence a Worker that is cut off from Manager

A Worker that loses its connection to Manager keeps rendering. If it can still reach shared storage, it can also still write there, because Blender checks for an existing frame before it renders that frame and not again when it saves. When the Worker times out, Manager marks it `error` and gives its task to another Worker right away. Then two computers write the same frames. Start these steps as soon as you suspect it. [Worker keep-running check](https://projects.blender.org/studio/flamenco/src/tag/v3.9.3/internal/worker/statemonitor.go) · [Worker timeout](https://projects.blender.org/studio/flamenco/src/tag/v3.9.3/internal/manager/timeout_checker/workers.go) · [Blender 5.3.0 frame check](https://github.com/blender/blender/blob/v5.3.0/source/blender/render/intern/pipeline.cc#L2580-L2583)

1. **Pause the job** in Manager, and go on without waiting. If the Worker has not timed out yet, this holds its task instead of giving it to another Worker. (Flamenco's status page calls `paused` "not yet implemented", but 3.9.3 has it.) [What Manager does with the task](https://projects.blender.org/studio/flamenco/src/tag/v3.9.3/internal/manager/task_state_machine/worker_requeue.go)
2. **Stop the old writer.** Go to the computer, quit the Worker, and check that no Blender process is left. If it does not respond, switch it off. This is the simplest and safest fence. Only if nobody can reach the computer, revoke its access to storage as described below.
3. **Wait until nothing in the job is running.** Tasks on other Workers finish first. Then the job shows `paused`, or `completed` or `failed` if that was its last work. If it goes back to `active`, pause it again.
4. **Check the frames.** Blender writes an EXR directly under its final name, so a render that was stopped can leave a cut-off file there. A retry sees that the file exists and skips it. Decode every frame in the output directory and move the ones that fail to a separate folder. If the scene writes a separate file for each stereo view, move all views of that frame, because Blender skips a frame when one of them exists.
5. **Resume.** If you moved away frames that belong to completed tasks, use **Requeue** on those tasks first. Then use **Requeue** on the job if it is `paused` or `failed`. In a job that is already `completed`, requeueing one task runs all of them again, which skips the frames that exist. Requeue other jobs you paused only if they show `paused` or `failed`. At the end, check again that every expected frame exists and decodes, whatever status Manager shows.

This command decodes every EXR in a folder with Blender's own Python, lists the files that fail, and ends with an error if there are any or if it finds no files. Run it in a Linux or macOS shell. It does not notice missing frames.

```sh
blender -b --factory-startup --python-exit-code 1 --python-expr '
import glob, os, sys, OpenImageIO as oiio
files = sorted(glob.glob(os.path.join(glob.escape(sys.argv[-1]), "*.exr")))
bad = []
for f in files:
    part, count = 0, 1
    while part < count:
        image = oiio.ImageBuf(f, part, 0)
        good = image.read(part, 0, True)
        if image.geterror() or not good:
            bad.append(f)
            break
        part, count = part + 1, image.nsubimages
print(f"{len(files)} files, {len(bad)} bad", *bad, sep="\n")
sys.exit(1 if bad or not files else 0)
' -- /path/to/output
```

### Revoke access on a Samba server

Prepare this before you need it. Give each Worker its own storage login. With a shared login, revoking one Worker cuts off all of them. List every share that reaches the output directory, including shares of a parent folder, and keep guest access off on them.

Closing a share disconnects every Worker that uses it for a moment, which can break the frames they are writing. Pause the other jobs on it too. Then look at the lost Worker's task in Manager. If it is still held by that Worker or is `paused`, wait until nothing else is running. If another Worker already has it, don't wait, because both are writing the same frames. In that case, check the frames of every job on the share in step 4, and pause a job again if it returns to `active`.

As root on the server, for a Worker that logs in as `worker-a`:

1. In `smb.conf`, add the login to `invalid users` in the section of **every** share on your list. This line replaces an `invalid users` line under `[global]`, so copy the names from there as well.

   ```ini
   [render]
   invalid users = worker-a
   ```

2. Load the change, then close **every** share on your list. A wrong share name gives no error.

   ```sh
   smbcontrol smbd reload-config
   smbcontrol smbd close-share render
   ```

3. Run `smbstatus`. Its first table gives the process number (PID) of each login. The old login's PID must not appear next to any share on your list, or next to any open file under the output directory. Then try to write a test file through each share with the old login, which must fail, and with the login of another Worker, which must work.

Do not use `close-denied-share` for this. On a share with `force user`, or when the login was only removed from `write list`, it left the old Worker's open file writable in our test on Samba 4.19.5 and printed nothing. `reload-config` alone never closes an open file, and `close-share` alone lets the Worker connect again. [smbcontrol](https://www.samba.org/samba/docs/current/man-html/smbcontrol.1.html) · [smbstatus](https://www.samba.org/samba/docs/current/man-html/smbstatus.1.html)

On Windows or a NAS the order is the same: deny the login on every share, close its sessions and open files, check that none are left, and test a write. We have not tested those systems. NFS usually trusts the computer rather than a login, so stop the computer or cut it off from the storage server.

### If you can't stop it

Treat the output directory as unusable. The output path is fixed when a job is submitted, so **Cancel** the old job and submit a new one with a new output directory that the old login can't write to. Deliver from a place where Workers have no write access.

### Bring the Worker back

Keep its storage access revoked until its Worker program is stopped and no Blender process is left on it. Then undo the `invalid users` change on every share, run `smbcontrol smbd reload-config`, write a test file with that login, and start the Worker. Don't start it earlier: tasks that fail because it can't write count against it, and Manager can block it from the job.

The Samba steps were run on one computer, and Flamenco's behavior was read in its source. Nothing here was tested with two computers or a real network failure. Rehearse it on a disposable job and share before you rely on it.
