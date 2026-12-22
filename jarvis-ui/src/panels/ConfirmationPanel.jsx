export default function ConfirmationPanel({ pending, onConfirm, onCancel, busy }) {
  if (!pending) return null;

  return (
    <div className="modal-backdrop" role="alertdialog" aria-modal="true" aria-label="Confirmation Required">
      <div className="hud-panel confirm-modal">
        <div className="panel-header">
          <h2>CONFIRMATION REQUIRED</h2>
        </div>
        <p className="confirm-action-name">Action: {pending.action}</p>
        <p className="confirm-description">{pending.description}</p>
        {pending.arguments && Object.keys(pending.arguments).length > 0 && (
          <pre className="confirm-args">{JSON.stringify(pending.arguments, null, 2)}</pre>
        )}
        <div className="modal-actions">
          <button
            type="button"
            className="hud-mini-btn"
            onClick={() => onCancel(pending.confirmation_id)}
            disabled={busy}
          >
            Cancel
          </button>
          <button
            type="button"
            className="hud-send-btn danger-fill"
            onClick={() => onConfirm(pending.confirmation_id)}
            disabled={busy}
          >
            Confirm Action
          </button>
        </div>
      </div>
    </div>
  );
}
