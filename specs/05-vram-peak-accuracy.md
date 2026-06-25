# Spec 05: Accurate VRAM Peak Tracking

## Problem

App.jsx:94 resets `peak` to `0` inside the `useEffect` that fires when `anyLoading` becomes true:

```js
setVramStats((prev) => ({ ...prev, peak: 0 }))
```

This has two bugs:

1. **Race window**: The reset fires immediately, but the first `/stats` poll is async. There's a
   brief interval where `peak` shows `0` even though the GPU is already busy.

2. **Cross-send comparison impossible**: The peak from the previous send is destroyed the moment
   a new send starts. If a user wants to compare peak VRAM across two different prompts, the
   first peak is gone before they can note it.

## Goal

- Peak is never falsely shown as `0` mid-inference.
- The previous peak is preserved until the new inference's peak actually exceeds it (or until
  the user explicitly resets it).

## Approach

Track `peak` as a session-level high-water mark, separate from the per-send current value. Add an
explicit "Reset Peak" button so the user controls when the baseline resets.

## Frontend Changes (`frontend/src/App.jsx`)

**State change**: split `vramStats` into `vramCurrent` and `vramPeak`:

```js
const [vramCurrent, setVramCurrent] = useState(0)
const [vramPeak, setVramPeak] = useState(0)
```

**VRAM poll callback** (used in both the interval and the final poll):

```js
const handleVramPoll = useCallback((mb) => {
  setVramCurrent(mb)
  setVramPeak((prev) => Math.max(prev, mb))
}, [])
```

**Remove the `peak: 0` reset** from the `anyLoading` useEffect. Replace the whole effect with:

```js
useEffect(() => {
  if (!anyLoading) return
  const poll = async () => {
    try {
      const resp = await fetch('/stats')
      const data = await resp.json()
      handleVramPoll(data.vram_mb || 0)
    } catch {}
  }
  poll()
  const id = setInterval(poll, 300)
  return () => clearInterval(id)
}, [anyLoading, handleVramPoll])
```

Keep the final-poll `useEffect` on `anyLoading === false` to capture the last value.

**Add a Reset Peak button** in the header, next to the Peak display:

```jsx
<button
  onClick={() => setVramPeak(0)}
  className="text-[10px] text-gray-600 hover:text-gray-400 underline ml-1 transition"
>
  reset
</button>
```

## Acceptance Criteria

- Peak never drops to `0` while inference is running.
- Sending two prompts back-to-back preserves the higher of the two peaks until the user resets.
- "reset" button sets peak back to `0`.
- Current VRAM still updates every 300ms during inference.
