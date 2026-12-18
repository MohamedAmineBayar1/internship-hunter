import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { getCv, saveCv } from "../api";

export function MyCv({ notify }: { notify: (message: string) => void }) {
  const [original, setOriginal] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { getCv().then((result) => { setOriginal(result.text); setText(result.text); }).catch((reason: Error) => setError(`Could not load your CV: ${reason.message}`)); }, []);
  const save = async () => { try { await saveCv(text); setOriginal(text); notify("CV saved"); } catch (reason) { setError(`Could not save your CV: ${(reason as Error).message}`); } };
  return <section className="page-content"><div className="page-heading"><div><h1>My CV</h1><p>Edit the Markdown used for scoring and tailoring.</p></div><button className="button primary" disabled={text === original} onClick={() => void save()}>Save CV</button></div>
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="cv-columns"><label className="cv-editor">CV in Markdown<textarea value={text} onChange={(event) => setText(event.target.value)} spellCheck /></label><section><h2>Preview</h2><div className="markdown-preview"><ReactMarkdown>{text}</ReactMarkdown></div></section></div>
  </section>;
}
