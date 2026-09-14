# Spec 07: Panel Count Change Confirmation

## Problem

`handleCountChange` (App.jsx:125-129) calls `initPanels(n)` immediately, wiping all panel message
history with no warning. The panel count selector is a `<select>` directly adjacent to the text
input, making an accidental trigger easy. There is no undo.

## Goal

Changing panel count when any panel has messages requires a confirmation step before history is
cleared.

## Approach

If any panel has at least one message, show an inline confirmation in the toolbar rather than
immediately resetting. Keep the interaction lightweight — no modal, no separate dialog.

## Frontend Changes (`frontend/src/App.jsx`)

Add state for a pending count change:

```js
const [pendingCount, setPendingCount] = useState(null)
```

Modify `handleCountChange`:

```js
const handleCountChange = useCallback((e) => {
  const n = Number(e.target.value)
  const hasHistory = panels.some((p) => p.messages.length > 0)
  if (hasHistory) {
    setPendingCount(n)   // ask for confirmation instead of resetting immediately
  } else {
    setPanelCount(n)
    setPanels(initPanels(n))
  }
}, [panels])
```

Add confirm/cancel handlers:

```js
const confirmCountChange = useCallback(() => {
  if (pendingCount === null) return
  setPanelCount(pendingCount)
  setPanels(initPanels(pendingCount))
  setPendingCount(null)
}, [pendingCount])

const cancelCountChange = useCallback(() => setPendingCount(null), [])
```

In the toolbar, show an inline confirmation banner when `pendingCount !== null`:

```jsx
{pendingCount !== null && (
  <div className="flex items-center gap-2 px-4 py-2 bg-yellow-900/40 border border-yellow-700 rounded-xl text-xs text-yellow-300 shrink-0">
    <span>Switch to {pendingCount} panels? This clears all history.</span>
    <button onClick={confirmCountChange} className="text-yellow-200 underline hover:text-white">
      Confirm
    </button>
    <button onClick={cancelCountChange} className="text-gray-400 underline hover:text-white">
      Cancel
    </button>
  </div>
)}
```

Render this banner between the form and the panel grid (inside the `<form>` or as a sibling
below it).

When cancel is clicked, reset the `<select>` back to `panelCount`. Since the `<select>` is
controlled (`value={panelCount}`), this happens automatically because `panelCount` has not changed.

## Acceptance Criteria

- If no panel has any messages, changing panel count works immediately with no confirmation.
- If any panel has messages, a confirmation bar appears showing the target count and a warning.
- Confirming clears history and switches to the new count.
- Cancelling leaves the existing panels and history untouched; the `<select>` reverts to the
  current count.
- The selector is disabled while `anyLoading`, which prevents this interaction from racing with
  in-flight requests (existing behavior preserved).
