import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { articleLink } from "./links";

const url =
  "https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns";
const reply = {
  answer: `- Open **Files/Assets**, then Apps.\n- Choose YouTube.\n\nArticle URL: ${url}`,
  citations: [{ title: "How to Use YouTube with OptiSigns", url }],
};
const response = (body = reply, ok = true, status = 200) => ({
  ok,
  status,
  json: async () => body,
});
afterEach(() => vi.unstubAllGlobals());

describe("OptiBot chat", () => {
  it("shows the welcome suggestions and disables an empty send", () => {
    render(<App />);
    expect(
      screen.getByRole("heading", { name: /Hi, I’m OptiBot/ }),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "How do I add a YouTube video?" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
  });

  it("submits a suggestion once, shows loading, Markdown and a validated source, then clears", async () => {
    let finish!: (value: unknown) => void;
    const fetch = vi.fn(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    render(<App />);
    await user.click(
      screen.getByRole("button", { name: "How do I add a YouTube video?" }),
    );
    expect(screen.getByRole("status")).toBeVisible();
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "Another question" } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.submit(input.closest("form")!);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(
      screen.getByRole("button", { name: "New Conversation" }),
    ).toBeDisabled();
    finish(response());
    expect(
      await screen.findByRole("link", { name: /How to Use YouTube/ }),
    ).toHaveAttribute("href", url);
    expect(screen.getByText("Files/Assets").tagName).toBe("STRONG");
    expect(fetch.mock.calls[0]).toEqual([
      "/api/chat",
      expect.objectContaining({
        body: JSON.stringify({ message: "How do I add a YouTube video?" }),
      }),
    ]);
    await user.click(screen.getByRole("button", { name: "New Conversation" }));
    expect(screen.queryByLabelText("OptiBot response")).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /Hi, I’m OptiBot/ }),
    ).toBeVisible();
  });

  it("Enter sends, Shift+Enter creates a newline, and failed requests can retry without a second user bubble", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(response(reply, false, 503))
      .mockResolvedValueOnce(response());
    vi.stubGlobal("fetch", fetch);
    const user = userEvent.setup();
    render(<App />);
    const input = screen.getByRole("textbox");
    await user.type(input, "How do I add");
    await user.keyboard("{Shift>}{Enter}{/Shift}a YouTube video?");
    expect(fetch).not.toHaveBeenCalled();
    expect(input).toHaveValue("How do I add\na YouTube video?");
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please try again",
    );
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("link", { name: /How to Use YouTube/ });
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(screen.getAllByLabelText("Your message")).toHaveLength(1);
  });

  it("copies the original response with its Article URL", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response()));
    const user = userEvent.setup();
    const writeText = vi
      .spyOn(navigator.clipboard, "writeText")
      .mockResolvedValue();
    render(<App />);
    await user.click(
      screen.getByRole("button", { name: "How do I add a YouTube video?" }),
    );
    await screen.findByLabelText("OptiBot response");
    await user.click(screen.getByRole("button", { name: "Copy response" }));
    expect(writeText).toHaveBeenCalledWith(reply.answer);
    expect(screen.getByText("Copied")).toBeVisible();
  });

  it("does not execute HTML or expose dangerous/external citation links", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        response({
          answer:
            "<script>alert(1)</script>\n\n[bad](javascript:alert%281%29)\n\n![tracking](https://evil.example/image)",
          citations: [
            { title: "unsafe", url: "javascript:alert(1)" },
            {
              title: "wrong host",
              url: "https://support.optisigns.com.evil.example/hc/en-us/articles/1-Test",
            },
          ],
        }),
      ),
    );
    const user = userEvent.setup();
    render(<App />);
    await user.click(
      screen.getByRole("button", { name: "How do I add a YouTube video?" }),
    );
    const message = await screen.findByLabelText("OptiBot response");
    await waitFor(() =>
      expect(screen.queryByRole("status")).not.toBeInTheDocument(),
    );
    expect(message.querySelector("script")).toBeNull();
    expect(message.querySelector("img")).toBeNull();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

it("only accepts HTTPS OptiSigns Article citation URLs", () => {
  expect(articleLink(url)).toBe(true);
  for (const invalid of [
    "javascript:alert(1)",
    "http://support.optisigns.com/hc/en-us/articles/1",
    url + "?secret=x",
    url + "#fragment",
    "https://user:pass@support.optisigns.com/hc/en-us/articles/1",
    "https://evil.example/",
  ])
    expect(articleLink(invalid)).toBe(false);
});

it("restores actual session conversations without another API call", async () => {
  const fetch = vi.fn().mockResolvedValue(response());
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<App />);
  await user.click(
    screen.getByRole("button", { name: "How do I add a YouTube video?" }),
  );
  await screen.findByRole("button", { name: "Copy response" });
  await user.click(screen.getByRole("button", { name: "New Conversation" }));
  expect(screen.queryByLabelText("Your message")).not.toBeInTheDocument();
  await user.click(
    within(
      screen.getByRole("navigation", { name: "Recent conversations" }),
    ).getByRole("button", { name: "How do I add a YouTube video?" }),
  );
  expect(screen.getByLabelText("Your message")).toBeVisible();
  expect(
    screen.getByRole("link", { name: /How to Use YouTube/ }),
  ).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
});
