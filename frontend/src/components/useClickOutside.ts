import { useEffect } from "react";
import type { RefObject } from "react";

// Takes the ref of an element, whether it is active and a function; calls the
// function when a mouse button is pressed outside the element while it is
// active, as to close an open menu. Returns nothing.
export function useClickOutside(
  ref: RefObject<HTMLElement | null>,
  active: boolean,
  onOutside: () => void,
) {

  useEffect(() => {

    if (!active) {
      return;
    }

    function handleClickOutside(event: MouseEvent) {
      if (
        ref.current &&
        !ref.current.contains(event.target as Node)
      ) {
        onOutside();
      }
    }

    document.addEventListener("mousedown", handleClickOutside, true);

    return () =>
      document.removeEventListener("mousedown", handleClickOutside, true);

  }, [ref, active, onOutside]);

}
