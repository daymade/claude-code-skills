-- Remote IME Guard supervisor for Hammerspoon
-- Managed by macos-remote-ime-guard skill:
--   1. Bypasses DoubaoIme HID/Session vk=0 drops via a keyDown-only HID tap (zero tap-fighting)
--   2. Auto-switches Mac to ASCII (ABC/US) on remote Unicode text injection (buffering first burst cleanly)
--   3. Auto-restores saved CJK IME on physical Mac keyboard/trackpad input

local M = {}

local configDir = hs.configdir or ((os.getenv("HOME") or "") .. "/.hammerspoon")
local binPath = configDir .. "/remote-ime-guard/remote-ime-guard"
local statusPath = configDir .. "/remote-ime-guard.status"
local task = nil
local restartTimer = nil
local stopping = false
local startedAt = 0
local consecutiveFailures = 0
local maxRapidFailures = 3

local function stopRestartTimer()
	if restartTimer then
		restartTimer:stop()
		restartTimer = nil
	end
end

local function terminatePriorHammerspoonInstance(hsPid)
	-- Terminate only an existing Hammerspoon-managed child instance under this Hammerspoon PID,
	-- never touching isolated self-test (--extra-pid) runs or signaling our own shell.
	if tostring(hsPid):match("^%d+$") then
		hs.execute(string.format("/usr/bin/pkill -TERM -P %s -x remote-ime-guard 2>/dev/null || true", tostring(hsPid)))
	end
end

function M.stop()
	stopping = true
	stopRestartTimer()
	if task then
		if task:isRunning() then
			task:terminate()
		end
		task = nil
	end
	terminatePriorHammerspoonInstance(tostring(hs.processInfo.processID))
end

function M.start()
	stopping = false
	stopRestartTimer()

	if task and task:isRunning() then
		return true
	end

	local hsPid = tostring(hs.processInfo.processID)
	terminatePriorHammerspoonInstance(hsPid)

	startedAt = os.time()
	local thisTask = nil
	thisTask = hs.task.new(binPath, function(exitCode, _stdOut, _stdErr)
		if task ~= thisTask then
			return
		end
		task = nil
		if stopping then
			return
		end
		local livedSec = os.time() - startedAt
		if livedSec >= 10 then
			consecutiveFailures = 0
		else
			consecutiveFailures = consecutiveFailures + 1
		end
		if consecutiveFailures >= maxRapidFailures then
			hs.printf(
				"[remote-ime-guard] stopped auto-restarting after %d rapid failures (last exit=%s); check Accessibility & ~/Library/Logs/remote-ime-guard.log",
				consecutiveFailures,
				tostring(exitCode)
			)
			return
		end
		local delay = math.min(16, 2 ^ consecutiveFailures)
		restartTimer = hs.timer.doAfter(delay, function()
			restartTimer = nil
			if not stopping then
				M.start()
			end
		end)
	end, { "--parent-pid", hsPid, "--status-file", statusPath })

	task = thisTask
	if not task then
		hs.printf("[remote-ime-guard] failed to create hs.task for %s", binPath)
		return false
	end

	local ok = task:start()
	if not ok then
		hs.printf("[remote-ime-guard] failed to start %s", binPath)
		task = nil
		return false
	end
	return true
end

function M.status()
	local f = io.open(statusPath, "r")
	local body = f and f:read("*a") or "(no status file)"
	if f then
		f:close()
	end
	return {
		running = (task ~= nil and task:isRunning()),
		pid = task and task:pid() or nil,
		consecutiveFailures = consecutiveFailures,
		statusFile = body,
	}
end

local prevShutdown = hs.shutdownCallback
hs.shutdownCallback = function()
	M.stop()
	if type(prevShutdown) == "function" then
		pcall(prevShutdown)
	end
end

return M
