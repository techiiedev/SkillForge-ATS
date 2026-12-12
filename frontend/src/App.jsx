import { useState, useRef } from "react";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export default function App() {
  const [sessionId] = useState(() => "sess_" + Math.random().toString(36).slice(2, 10));
  const [userId] = useState("user_" + Math.random().toString(36).slice(2, 8));
  const [mode, setMode] = useState("upload");
  const [targetRole, setTargetRole] = useState("");
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      text: "Welcome to SkillForge ATS. Upload your existing PDF resume to optimize it, or switch to 'Create from Scratch' to build a tailored CV step-by-step.",
      meta: null,
    },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [downloadUrl, setDownloadUrl] = useState(null);
  const fileRef = useRef(null);

  const handlePdfUpload = async (e) => {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return;

    setLoading(true);
    setMessages((prev) => [
      ...prev,
      { role: "user", text: `Uploaded: ${file.name} (Target: ${targetRole || "General Role"})` },
    ]);

    const formData = new FormData();
    formData.append("user_id", userId);
    formData.append("session_id", sessionId);
    formData.append("target_role", targetRole || "Target Role");
    formData.append("file", file);

    try {
      const res = await fetch(`${API_BASE}/api/upload-pdf`, { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: data.reply,
          meta: `Engine: ${data.model_used}${data.fallback_triggered ? " (Fallback Active)" : ""}`,
        },
      ]);
      if (data.download_url) setDownloadUrl(`${API_BASE}${data.download_url}`);
    } catch (err) {
      setMessages((prev) => [...prev, { role: "assistant", text: `Error: ${err.message}` }]);
    } finally {
      setLoading(false);
    }
  };

  const handleChatSubmit = async (e) => {
    e.preventDefault();
    if (!input.trim() || loading) return;

    const userMsg = input.trim();
    setInput("");
    setLoading(true);
    setMessages((prev) => [...prev, { role: "user", text: userMsg }]);

    try {
      const res = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, session_id: sessionId, message: userMsg }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Request failed");

      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: data.reply,
          meta: `Engine: ${data.model_used}${data.fallback_triggered ? " (Fallback Active)" : ""}`,
        },
      ]);
      if (data.download_url) setDownloadUrl(`${API_BASE}${data.download_url}`);
    } catch (err) {
      setMessages((prev) => [...prev, { role: "assistant", text: `Error: ${err.message}` }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 820, margin: "2rem auto", fontFamily: "system-ui, sans-serif", padding: "0 1rem" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1.25rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>SkillForge ATS</h2>
          <small style={{ color: "#555" }}>Multi-Agent Resume Optimizer &amp; Career Pivot Engine</small>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button onClick={() => setMode("upload")} style={{ padding: "6px 12px", fontWeight: mode === "upload" ? "bold" : "normal" }}>
            Optimize PDF
          </button>
          <button onClick={() => setMode("scratch")} style={{ padding: "6px 12px", fontWeight: mode === "scratch" ? "bold" : "normal" }}>
            Create from Scratch
          </button>
        </div>
      </header>

      {mode === "upload" && (
        <form onSubmit={handlePdfUpload} style={{ display: "flex", gap: 8, marginBottom: "1rem", flexWrap: "wrap" }}>
          <input
            type="text"
            placeholder="Target Role (e.g., AI/ML Engineer)"
            value={targetRole}
            onChange={(e) => setTargetRole(e.target.value)}
            style={{ flex: 1, padding: 8 }}
          />
          <input type="file" accept="application/pdf" ref={fileRef} required />
          <button type="submit" disabled={loading} style={{ padding: "8px 16px" }}>
            {loading ? "Processing..." : "Upload & Optimize"}
          </button>
        </form>
      )}

      <div style={{ border: "1px solid #d1d5db", borderRadius: 8, padding: 16, minHeight: 340, maxHeight: 480, overflowY: "auto", marginBottom: 12 }}>
        {messages.map((m, i) => (
          <div key={i} style={{ marginBottom: 14, textAlign: m.role === "user" ? "right" : "left" }}>
            <div
              style={{
                display: "inline-block",
                padding: "10px 14px",
                borderRadius: 10,
                background: m.role === "user" ? "#1d4ed8" : "#f3f4f6",
                color: m.role === "user" ? "#fff" : "#111827",
                whiteSpace: "pre-wrap",
                maxWidth: "85%",
                textAlign: "left",
              }}
            >
              {m.text}
              {m.meta && (
                <div style={{ fontSize: "0.75rem", opacity: 0.7, marginTop: 6 }}>{m.meta}</div>
              )}
            </div>
          </div>
        ))}
      </div>

      {downloadUrl && (
        <div style={{ marginBottom: 12, padding: 12, background: "#ecfdf5", border: "1px solid #10b981", borderRadius: 8 }}>
          <strong>ATS-Optimized PDF Ready: </strong>
          <a href={downloadUrl} target="_blank" rel="noreferrer">
            Download SkillForge_ATS_Resume.pdf
          </a>
        </div>
      )}

      <form onSubmit={handleChatSubmit} style={{ display: "flex", gap: 8 }}>
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={
            mode === "scratch"
              ? "Type 'Create my CV' or answer the intake questions..."
              : "Request refinements (e.g., 'Highlight Python and REST API metrics')..."
          }
          style={{ flex: 1, padding: 10 }}
        />
        <button type="submit" disabled={loading} style={{ padding: "10px 18px" }}>
          Send
        </button>
      </form>
    </div>
  );
}