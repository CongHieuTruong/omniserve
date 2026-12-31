"use client";

import { FormEvent, useState } from "react";

type Citation = {
  title: string;
  content: string;
  score: number;
};

export default function Home() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<Citation[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus("");
    setAnswer("");
    setCitations([]);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "RAG request failed");
      setAnswer(result.answer);
      setCitations(result.citations);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "RAG request failed");
    } finally {
      setBusy(false);
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy(true);
    setStatus("");
    try {
      const response = await fetch("/api/documents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: form.get("title"),
          content: form.get("content"),
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "Document indexing failed");
      setStatus(`Indexed ${result.chunks_indexed} chunks.`);
      formElement.reset();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Document indexing failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <header>
        <p className="eyebrow">OMNISERVE / KNOWLEDGE</p>
        <h1>Hybrid RAG</h1>
        <p className="subtitle">Index notes, then ask questions grounded in your sources.</p>
      </header>
      <section className="panel">
        <h2>Add a source</h2>
        <form onSubmit={upload} className="stack">
          <input name="title" placeholder="Document title" required maxLength={300} />
          <textarea
            name="content"
            placeholder="Paste the source text to index"
            required
            maxLength={100000}
            rows={5}
          />
          <button disabled={busy}>Index document</button>
        </form>
      </section>
      <section className="panel">
        <h2>Ask your knowledge base</h2>
        <form onSubmit={ask} className="stack">
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Ask a question about indexed documents"
            required
            maxLength={8000}
            rows={3}
          />
          <button disabled={busy}>{busy ? "Working..." : "Ask"}</button>
        </form>
        {status && <p role="status" className="status">{status}</p>}
        {answer && <div className="answer"><h3>Answer</h3><p>{answer}</p></div>}
        {citations.length > 0 && (
          <div className="sources">
            <h3>Sources</h3>
            {citations.map((item, index) => (
              <article key={`${item.title}-${index}`}>
                <strong>{item.title}</strong>
                <p>{item.content}</p>
              </article>
            ))}
          </div>
        )}
      </section>
      <footer>Vector similarity + PostgreSQL full-text retrieval</footer>
    </main>
  );
}
