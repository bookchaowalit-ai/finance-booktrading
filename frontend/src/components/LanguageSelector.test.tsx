/**
 * The language button accessible name must contain the text it shows (axe: label-content-name-mismatch).
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import LanguageSelector from "./LanguageSelector";

let pathname = "/th";
vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn() }),
}));

// Node 26 has its own empty localStorage that hides the jsdom one.
vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {} });
window.matchMedia = vi.fn().mockReturnValue({ matches: false }) as unknown as typeof window.matchMedia;

describe("LanguageSelector", () => {
  it.each([
    ["/th", "ไทย"],
    ["/en", "English"],
  ])("names the language button with its visible text on %s", (path, visible) => {
    pathname = path;
    render(<LanguageSelector />);

    const button = screen.getByText(visible).closest("button");

    expect(button).toHaveAccessibleName(`${visible}, select language`);
  });
});
