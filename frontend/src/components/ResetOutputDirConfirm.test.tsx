import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ConfirmDialog from "./ConfirmDialog";
import ResetOutputDirConfirm from "./ResetOutputDirConfirm";

afterEach(cleanup);

describe("ConfirmDialog", () => {

  it("says what is confirmed, and answers with the button clicked", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog title="Kill program?" confirmLabel="Kill" onConfirm={onConfirm} onCancel={onCancel}>
        <p>every process at once</p>
      </ConfirmDialog>
    );

    expect(screen.getByRole("dialog", { name: "Kill program?" })).toHaveTextContent("every process at once");

    fireEvent.click(screen.getByRole("button", { name: "Kill" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onCancel).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

});

describe("ResetOutputDirConfirm", () => {

  const renderConfirm = (isPending: boolean, error: string | null) => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ResetOutputDirConfirm
        outputDir="/tmp/out"
        isPending={isPending}
        error={error}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );
    return { onConfirm, onCancel };
  };

  it("names the directory that is emptied, and resets only when confirmed", () => {
    const { onConfirm, onCancel } = renderConfirm(false, null);

    expect(screen.getByRole("dialog", { name: "Reset output directory?" })).toHaveTextContent("/tmp/out");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("takes no other click while it resets", () => {
    renderConfirm(true, null);

    expect(screen.getByRole("button", { name: "Resetting..." })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("shows why the reset failed", () => {
    renderConfirm(false, "a run is in progress");

    expect(screen.getByText("a run is in progress")).toBeInTheDocument();
  });

});
