import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  AlertCircle,
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  Bot,
  CalendarDays,
  Check,
  Copy,
  FileText,
  Monitor,
  Plus,
  RotateCcw,
  User,
  Wifi,
  Play,
  Menu,
  X,
  MessageSquare,
  ChevronRight,
} from "lucide-react";
import { articleLink, safeLink } from "./links";

type Citation = { title: string | null; url: string };
type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  citations?: Citation[];
  retry?: string;
  timestamp?: number;
};
const suggestions = [
  {
    icon: Play,
    title: "Add a YouTube video",
    question: "How do I add a YouTube video?",
    description: "Bring video to your screens",
  },
  {
    icon: Monitor,
    title: "Set up a screen",
    question: "How do I set up and pair a screen?",
    description: "Get your first display connected",
  },
  {
    icon: CalendarDays,
    title: "Create a schedule",
    question: "How do I create a content schedule?",
    description: "Show the right content, on time",
  },
  {
    icon: Wifi,
    title: "Understand offline playback",
    question: "What happens if the internet connection is lost?",
    description: "Know what keeps playing",
  },
];

function AssistantMessage({
  message,
  onRetry,
}: {
  message: Message;
  onRetry: (message: Message) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const citations = (message.citations || []).filter((c) => articleLink(c.url));
  // Source lines remain visible in the cards and in copied text, without repeating them in the prose.
  const body = message.text
    .split("\n")
    .filter(
      (line) => !citations.some((c) => line.trim() === `Article URL: ${c.url}`),
    )
    .join("\n")
    .trim();
  async function copy() {
    try {
      await navigator.clipboard.writeText(message.text);
      setCopied(true);
      setCopyFailed(false);
    } catch {
      setCopyFailed(true);
    }
  }
  return (
    <article
      className={`assistant-message ${message.retry ? "error-message" : ""}`}
      aria-label="OptiBot response"
    >
      <div className="avatar bot-avatar">
        <Bot size={20} />
      </div>
      <div className="assistant-card">
        <div className="message-heading">
          <div>
            <strong>OptiBot</strong>
            <span className="assistant-caption">Support Guide</span>
          </div>
          {!message.retry && (
            <button
              className="text-button"
              onClick={copy}
              aria-label="Copy response"
            >
              {copied ? <Check size={14} /> : <Copy size={14} />}{" "}
              {copied ? "Copied" : copyFailed ? "Could not copy" : "Copy"}
            </button>
          )}
        </div>
        {message.retry ? (
          <div className="error-content" role="alert">
            <AlertCircle size={19} />
            <p>{message.text}</p>
          </div>
        ) : (
          <div className="markdown">
            <ReactMarkdown
              skipHtml
              components={{
                a: ({ href, children }) =>
                  href && safeLink(href) ? (
                    <a href={href} target="_blank" rel="noopener noreferrer">
                      {children}
                    </a>
                  ) : (
                    <span>{children}</span>
                  ),
                img: () => null,
              }}
            >
              {body}
            </ReactMarkdown>
          </div>
        )}
        {citations.length > 0 && (
          <section className="sources" aria-label="Article sources">
            <div className="sources-label">
              <BookOpen size={13} />{" "}
              {citations.length === 1 ? "Source" : "Sources"}
            </div>
            <div className="source-grid">
              {citations.map((c) => (
                <a
                  className="source-card"
                  key={c.url}
                  href={c.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <div className="source-icon">
                    <FileText size={18} />
                  </div>
                  <div className="source-content">
                    <strong>
                      {c.title || "OptiSigns Help Center article"}
                    </strong>
                    <span>Article URL: {c.url}</span>
                  </div>
                  <ArrowUpRight size={16} className="source-arrow" />
                </a>
              ))}
            </div>
          </section>
        )}
        <div className="message-actions">
          {message.retry ? (
            <button className="text-button" onClick={() => onRetry(message)}>
              <RotateCcw size={14} />
              Try again
            </button>
          ) : null}
        </div>
      </div>
    </article>
  );
}

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversationId, setConversationId] = useState<string>(() =>
    crypto.randomUUID(),
  );
  const [history, setHistory] = useState<Record<string, Message[]>>({});
  const [sidebarOpen, setSidebarOpen] = useState(false);
  useEffect(() => {
    if (messages.length)
      setHistory((previous) => ({ ...previous, [conversationId]: messages }));
  }, [messages, conversationId]);
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const sidebar = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!sidebarOpen) return;
    const panel = sidebar.current;
    panel?.querySelector<HTMLButtonElement>("button")?.focus();
    const trap = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const buttons = Array.from(
        panel?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ||
          [],
      ).filter((button) => button.offsetParent !== null);
      const first = buttons[0],
        last = buttons.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", trap);
    return () => {
      document.removeEventListener("keydown", trap);
      document.querySelector<HTMLButtonElement>(".menu-toggle")?.focus();
    };
  }, [sidebarOpen]);
  const busy = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    end.current?.scrollIntoView?.({
      behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
        ? "instant"
        : "smooth",
      block: "end",
    });
  }, [messages, loading]);
  useEffect(() => {
    if (input.current) {
      input.current.style.height = "24px";
      input.current.style.height = `${Math.min(144, Math.max(24, input.current.scrollHeight))}px`;
    }
  }, [draft]);

  async function send(question: string, retryId?: string) {
    const text = question.trim();
    if (!text || text.length > 4000 || busy.current) return;
    busy.current = true;
    setLoading(true);
    setDraft("");
    setMessages((previous) =>
      retryId
        ? previous.filter((m) => m.id !== retryId)
        : [
            ...previous,
            {
              id: crypto.randomUUID(),
              role: "user",
              text,
              timestamp: Date.now(),
            },
          ],
    );
    const controller = new AbortController();
    active.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 90_000);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
        signal: controller.signal,
      });
      if (!response.ok)
        throw new Error(
          response.status === 429
            ? "The assistant is rate limited. Please wait a moment and try again."
            : "We couldn’t get an answer right now. Please try again.",
        );
      const data = await response.json();
      if (
        !data ||
        typeof data.answer !== "string" ||
        !data.answer.trim() ||
        !Array.isArray(data.citations)
      )
        throw new Error(
          "The assistant returned an incomplete response. Please try again.",
        );
      const seen = new Set<string>();
      const citations: Citation[] = data.citations
        .filter((c: Citation) => {
          if (
            !c ||
            typeof c.url !== "string" ||
            !articleLink(c.url) ||
            seen.has(c.url)
          )
            return false;
          seen.add(c.url);
          return true;
        })
        .slice(0, 3)
        .map((c: Citation) => ({
          url: c.url,
          title: typeof c.title === "string" ? c.title : null,
        }));
      setMessages((previous) => [
        ...previous,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          timestamp: Date.now(),
          text: data.answer,
          citations,
        },
      ]);
    } catch (error) {
      const message = controller.signal.aborted
        ? "This request took too long. Please try again."
        : error instanceof Error && error.message !== "Failed to fetch"
          ? error.message
          : "Couldn’t reach the assistant. Check that the backend is running, then try again.";
      setMessages((previous) => [
        ...previous,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          timestamp: Date.now(),
          text: message,
          retry: text,
        },
      ]);
    } finally {
      window.clearTimeout(timeout);
      busy.current = false;
      setLoading(false);
      active.current = null;
      input.current?.focus();
    }
  }

  function newChat() {
    if (!busy.current) {
      setConversationId(crypto.randomUUID());
      setMessages([]);
      setSidebarOpen(false);
      setDraft("");
      input.current?.focus();
    }
  }
  return (
    <div className="app">
      {sidebarOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        />
      )}
      <aside
        ref={sidebar}
        className={`sidebar ${sidebarOpen ? "is-open" : ""}`}
        aria-label="Conversation navigation"
      >
        <div className="sidebar-brand">
          <div className="brand-icon">
            <Bot size={23} />
          </div>
          <div>
            <h1>OptiBot</h1>
            <span>HELP CENTER</span>
          </div>
          <button
            className="mobile-close icon-button"
            aria-label="Close sidebar"
            onClick={() => setSidebarOpen(false)}
          >
            <X size={18} />
          </button>
        </div>
        <button
          className="new-chat"
          onClick={newChat}
          disabled={loading}
          aria-label="New Conversation"
        >
          <Plus size={16} /> New Conversation
        </button>
        <div className="active-nav">
          <Bot size={17} /> AI Assistant
        </div>
        <div className="history-label">RECENT CONVERSATIONS</div>
        <nav className="history" aria-label="Recent conversations">
          {Object.keys(history).length === 0 && (
            <p>Your conversations will appear here.</p>
          )}
          {Object.entries(history)
            .reverse()
            .map(([id, entries]) => (
              <button
                key={id}
                disabled={loading}
                aria-current={id === conversationId ? "page" : undefined}
                onClick={() => {
                  setConversationId(id);
                  setMessages(entries);
                  setDraft("");
                  setSidebarOpen(false);
                }}
              >
                <MessageSquare size={15} />
                <span>{entries.find((m) => m.role === "user")?.text}</span>
              </button>
            ))}
        </nav>
        <div className="profile">
          <div className="avatar user-avatar">
            <User size={18} />
          </div>
          <div>
            <strong>Support User</strong>
            <span>Local demo session</span>
          </div>
        </div>
      </aside>
      <div className="workspace">
        <header className="header">
          <div className="header-inner">
            <div className="breadcrumb">
              <button
                className="menu-toggle icon-button"
                aria-label="Open sidebar"
                aria-expanded={sidebarOpen}
                onClick={() => setSidebarOpen(true)}
              >
                <Menu size={20} />
              </button>
              <span>Help Center</span>
              <ChevronRight size={14} />
              <strong>AI Assistant</strong>
            </div>
            <div className="header-right">
              <span className={`app-status ${loading ? "busy" : ""}`}>
                <i />
                {loading
                  ? "Responding"
                  : messages.at(-1)?.retry
                    ? "Request failed"
                    : "Ready for a question"}
              </span>
              <div className="avatar user-avatar">
                <User size={17} />
              </div>
            </div>
          </div>
        </header>
        <main className="conversation" aria-label="Chat conversation">
          {messages.length === 0 ? (
            <div className="welcome">
              <div className="welcome-icon">
                <Bot size={34} strokeWidth={1.6} />
              </div>
              <div className="eyebrow">A LITTLE HELP GOES A LONG WAY</div>
              <h2>
                Hi, I’m OptiBot.
                <br />
                <span>How can I help?</span>
              </h2>
              <p className="welcome-description">
                Ask me about OptiSigns. I’ll look for answers in the
                <br className="desktop-break" /> uploaded Help Center
                documentation, with sources you can check.
              </p>
              <div className="suggestions">
                {suggestions.map(
                  ({ icon: Icon, title, question, description }) => (
                    <button
                      key={title}
                      className="suggestion"
                      onClick={() => send(question)}
                      disabled={loading}
                      aria-label={question}
                    >
                      <div className="suggestion-icon">
                        <Icon size={19} strokeWidth={1.7} />
                      </div>
                      <div>
                        <strong>{title}</strong>
                        <span>{description}</span>
                      </div>
                      <ArrowUpRight size={16} className="suggestion-arrow" />
                    </button>
                  ),
                )}
              </div>
              <div className="welcome-note">
                <BookOpen size={13} /> Start with a question, leave with a
                source.
              </div>
            </div>
          ) : (
            <div className="thread">
              <div className="thread-context">
                <BookOpen size={13} /> OPTISIGNS HELP CENTER
              </div>
              <div role="log" aria-live="polite" aria-busy={loading}>
                {messages.map((message) =>
                  message.role === "user" ? (
                    <article
                      className="user-message"
                      key={message.id}
                      aria-label="Your message"
                    >
                      <div className="user-content">
                        <div className="user-meta">
                          You{" "}
                          <time>
                            {message.timestamp
                              ? new Date(message.timestamp).toLocaleTimeString(
                                  [],
                                  { hour: "2-digit", minute: "2-digit" },
                                )
                              : ""}
                          </time>
                        </div>
                        <div className="user-bubble">{message.text}</div>
                      </div>
                      <div className="avatar user-avatar">
                        <User size={17} />
                      </div>
                    </article>
                  ) : (
                    <AssistantMessage
                      key={message.id}
                      message={message}
                      onRetry={(m) => send(m.retry!, m.id)}
                    />
                  ),
                )}
                {loading && (
                  <article
                    className="assistant-message loading-message"
                    role="status"
                    aria-label="OptiBot is responding"
                  >
                    <div className="avatar bot-avatar">
                      <Bot size={20} />
                    </div>
                    <div className="loading-card">
                      <div className="typing-dots">
                        <i />
                        <i />
                        <i />
                      </div>
                      <span>Looking through the docs…</span>
                    </div>
                  </article>
                )}
              </div>
              <div ref={end} className="scroll-target" />
            </div>
          )}
        </main>
        <footer className="composer-area">
          <div className="composer-wrap">
            {messages.length > 0 && (
              <div className="question-chips" aria-label="Suggested questions">
                {suggestions
                  .slice(0, 3)
                  .map(({ title, question, icon: Icon }) => (
                    <button
                      key={title}
                      disabled={loading}
                      onClick={() => send(question)}
                    >
                      <Icon size={13} />
                      {title}
                    </button>
                  ))}
              </div>
            )}
            <form
              className="composer"
              onSubmit={(event) => {
                event.preventDefault();
                void send(draft);
              }}
            >
              <textarea
                ref={input}
                aria-label="Message OptiBot"
                placeholder="Ask anything about OptiSigns…"
                value={draft}
                rows={1}
                maxLength={4000}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault();
                    void send(draft);
                  }
                }}
              />
              <button
                className="send-button"
                type="submit"
                aria-label="Send message"
                disabled={!draft.trim() || loading}
              >
                <ArrowUp size={20} />
              </button>
            </form>
            <div className="composer-help">
              <span>Answers may be imperfect. Check the linked articles.</span>
              <span className="keyboard-hint">
                <kbd>↵</kbd> Send <span>·</span> Shift + Enter for a new line
              </span>
            </div>
            <div className="powered">
              Answers are AI-generated based on OptiSigns documentation. Powered
              by Gemini File Search.
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
