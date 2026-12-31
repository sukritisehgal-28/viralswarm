"use client";
import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import type { BrandView, CompanyView, DealView, PersonView, Terms } from "@/lib/types";
import { HOUR } from "@/lib/time";

type Info = Record<string, string | number | boolean>;
type Press = (move: string, info?: Info) => Promise<boolean>;

const NOT_SENT = "That couldn't be sent.";
const REFUSED: Record<string, string> = {
  stopped: "Everything is paused right now. Your deadline is paused too.",
  "too many": "That's more than we can take in one hour. Please try again later.",
};

const post = (path: string, body: object) =>
  fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

/** The key is the part of the link after #. Browsers never put that part in a request, so it stays out of every log. */
function useDeal() {
  const [key, setKey] = useState<string | null>(null);
  const [view, setView] = useState<DealView | null>(null);
  const [lost, setLost] = useState(false);
  const [offline, setOffline] = useState(false);
  const [skew, setSkew] = useState(0);
  const [said, setSaid] = useState("");
  const [sending, setSending] = useState(false);

  useEffect(() => {
    const read = () => { setView(null); setLost(false); setKey(location.hash.slice(1)); };
    read();
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, []);

  const look = useCallback(async () => {
    if (!key) return;
    try {
      const r = await post("/api/deal", { key });
      setOffline(false);
      if (r.status === 404 || r.status === 422) { setLost(true); return; }
      if (!r.ok) throw new Error();
      const v = (await r.json()) as DealView;
      setSkew(Date.parse(v.now) - Date.now());
      setView(v);
    } catch { setOffline(true); }
  }, [key]);

  const working = !!view?.last && !view.last.done && !view.stopped;
  const over = !!view && ["signed", "closed", "over", "left", "declined"].includes(view.stage);
  useEffect(() => {
    if (!key || lost) return;
    void look();
    const t = setInterval(() => { if (!document.hidden) void look(); }, working ? 1000 : over ? 20_000 : 3000);
    return () => clearInterval(t);
  }, [key, lost, look, working, over]);

  const press: Press = async (move, info = {}) => {
    setSending(true);
    setSaid("");
    try {
      const r = await post("/api/move", { key, move, info });
      if (r.status === 429 || r.status >= 500) throw new Error();   // the page is restarting: nobody saw this press
      const answer = r.ok ? ((await r.json()) as { said: string }).said : "refused";
      if (answer !== "ok") setSaid(REFUSED[answer] ?? NOT_SENT);
      await look();
      return answer === "ok";
    } catch {
      setSaid("That didn't reach us. Check your connection and try again.");
      return false;
    } finally { setSending(false); }
  };
  return { key, view, lost, offline, skew, said, press, busy: working || sending };
}

const money = (cents: number) => `$${(cents / 100).toLocaleString("en-US")}`;
const whole = (text: string) => { const n = Number(text.replace(/[$,\s]/g, "")); return Number.isInteger(n) && n > 0 ? n : null; };

function left(ms: number): string {
  if (ms <= 0) return "Time is up";
  const h = Math.floor(ms / HOUR), m = Math.floor((ms % HOUR) / 60_000), s = Math.floor((ms % 60_000) / 1000);
  return h >= 1 ? `${h} h ${m} min left` : m >= 1 ? `${m} min ${s} s left` : `${s} s left`;
}

function Deadline({ due, skew, speed, what }: { due: string | null; skew: number; speed: number; what: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  if (!due) return null;
  const at = new Date(Date.parse(due) - skew);
  return (
    <p className="due">
      <b>{left(at.getTime() - now)}</b>
      <span>{what} {at.toLocaleString("en-US", { weekday: "long", hour: "numeric", minute: "2-digit" })}, your time.</span>
      {speed > 1 && <span>Demo clock: an hour passes in {Math.round((3600 / speed) * 10) / 10} seconds.</span>}
    </p>
  );
}

/** A button that asks once more first, for anything that can't be taken back. */
function Sure({ label, full, ask, yes, act, busy, main }:
  { label: string; full?: string; ask: string; yes: string; act: () => void; busy: boolean; main?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!open) return <button type="button" className={main ? "main" : "quiet"} aria-label={full} disabled={busy} onClick={() => setOpen(true)}>{label}</button>;
  return (
    <div className="sure" role="group" aria-label={ask}>
      <p>{ask}</p>
      <button type="button" className="main" disabled={busy} autoFocus onClick={() => { setOpen(false); act(); }}>{yes}</button>
      <button type="button" className="quiet" onClick={() => setOpen(false)}>Go back</button>
    </div>
  );
}

function Dollars({ id, label, hint, button, busy, send, quiet, children }:
  { id: string; quiet?: boolean; label: string; hint?: ReactNode; button: string; busy: boolean; send: (n: number) => void; children?: ReactNode }) {
  const [text, setText] = useState("");
  const [wrong, setWrong] = useState(false);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const n = whole(text);
    setWrong(n === null);
    if (n !== null) send(n);
  };
  return (
    <form onSubmit={submit} noValidate>
      <label htmlFor={id}>{label}</label>
      <div className="amount"><span aria-hidden>$</span>
        <input id={id} inputMode="numeric" autoComplete="off" maxLength={11} value={text} onChange={(e) => setText(e.target.value)}
          aria-invalid={wrong} aria-describedby={`${id}-hint`} />
      </div>
      <p id={`${id}-hint`} className={wrong ? "wrong" : "sub"}>{wrong ? "Type a whole number of dollars, for example 2500." : hint}</p>
      {children}
      <button className={quiet ? "quiet" : "main"} disabled={busy}>{button}</button>
    </form>
  );
}

function TermList({ t }: { t: Terms }) {
  return (
    <ul className="terms">
      {t.idea && <li>The idea: {t.idea}</li>}
      <li>The brand may use the video for {t.usage_months} month{t.usage_months === 1 ? "" : "s"}</li>
      <li>You can still work with anyone else</li>
      <li>One short video, published within {t.publish_days} days of signing</li>
    </ul>
  );
}

const STEPS = ["Say yes", "Offers come in", "You choose", "You sign"];
const AT: Record<string, number> = { invited: 0, joined: 1, offers: 1, offers_in: 1, choice: 2, chosen: 2, contract: 3, person_signed: 4, signed: 4 };

function Steps({ stage }: { stage: string }) {
  const at = AT[stage];
  if (at === undefined) return null;
  return (
    <ol className="steps" aria-label="Where you are">
      {STEPS.map((s, i) => <li key={s} className={i < at ? "done" : ""} aria-current={i === at ? "step" : undefined}>{s}</li>)}
    </ol>
  );
}

const WHY: Record<string, [string, string]> = {
  no_reply: ["This has closed", "We didn't hear from you in time. Nothing was agreed, and you don't need to do anything."],
  said_no: ["Thanks for telling us", "Nothing was agreed. We won't write about this again."],
  no_offer: ["No offer reached your minimum", "Offers came in below the amount you set, so we haven't shown them. Nothing was agreed."],
  none_chosen: ["You took none of the offers", "The brands have been told. Nothing was agreed."],
  no_choice: ["The offers have ended", "No offer was chosen in time. Nothing was agreed."],
  not_signed: ["The contract has ended", "It wasn't signed in time, so it doesn't count."],
  refused: ["You decided not to sign", "The contract doesn't count, and nothing was agreed."],
  left: ["You've been removed", "Your messages, contact details and contract are deleted. We keep only scrambled codes of your name and address, so that we never write to you again."],
  not_countersigned: ["The brand didn't sign", "The contract needs both signatures, so it doesn't count. You're free to work with anyone."],
};

function Join({ v, press, busy }: { v: PersonView; press: Press; busy: boolean }) {
  const [adult, setAdult] = useState(false);
  const [missing, setMissing] = useState(false);
  return (
    <>
      <h1>Brands would like to make a video with you</h1>
      <p>If you say yes, they have 24 hours to send you an offer. You see all the offers at the same moment, and you can still turn every one of them down.</p>
      {v.idea && <blockquote><p>{v.idea.hook}</p><footer>One idea, from {v.idea.brand}. You can change any line, or say no to it.</footer></blockquote>}
      <Dollars id="least" label="What is the least you would accept?" button="Yes, show me offers" busy={busy}
        hint="Private. Brands never see this number, and offers below it are not shown to you."
        send={(dollars) => { setMissing(!adult); if (adult) void press("join", { adult, dollars }); }}>
        <label className="tick"><input id="adult" type="checkbox" checked={adult} onChange={(e) => { setAdult(e.target.checked); setMissing(false); }} /> I am 18 or over</label>
        {missing && <p className="wrong">This is only for people aged 18 or over.</p>}
      </Dollars>
      <Sure label="No thanks" ask="Say no to all of it? This closes the page." yes="Say no" busy={busy} act={() => void press("no_thanks")} />
    </>
  );
}

function MoreTime({ v, press, busy }: { v: PersonView; press: Press; busy: boolean }) {
  return v.more_time < 2 ? <button type="button" className="quiet" disabled={busy} onClick={() => void press("more_time")}>I need 24 more hours</button> : null;
}

function Choose({ v, press, busy }: { v: PersonView; press: Press; busy: boolean }) {
  const only = v.offers.length === 1 ? v.offers[0] : null;
  return (
    <>
      <h1>{only ? `${only.brand} made you an offer` : `You have ${v.offers.length} offers`}</h1>
      <p>Choosing one is not signing. You read the contract next, and you can still say no.
        {v.hidden > 0 && ` ${v.hidden === 1 ? "One more offer was" : `${v.hidden} more offers were`} below your minimum, so we left ${v.hidden === 1 ? "it" : "them"} out.`}</p>
      <div className="offers">{v.offers.map((o) => (
        <article key={o.brand_id}>
          <h2>{o.brand}</h2>
          <p className="price">{money(o.amount_cents)}</p>
          <TermList t={o.terms} />
          <Sure main label="Choose this offer" full={`Choose this offer from ${o.brand}`} yes="Yes, go on" busy={busy} act={() => void press("choose", { brand: o.brand_id })}
            ask={`Go on with ${o.brand} for ${money(o.amount_cents)}?${only ? "" : " The other offers end."}`} />
        </article>))}
      </div>
      {only && !v.countered && (
        <Dollars quiet id="counter" label="Or ask for a different amount" button="Send my counteroffer" busy={busy}
          hint={`You can do this once. If ${only.brand} says no, its offer still stands.`} send={(dollars) => void press("counter", { dollars })} />
      )}
      <div className="row"><MoreTime v={v} press={press} busy={busy} />
        <Sure label={only ? "Turn it down" : "Take none of them"} ask="Say no and close this page?" yes="Yes, say no" busy={busy} act={() => void press("none")} /></div>
    </>
  );
}

function Sign({ v, press, busy }: { v: PersonView; press: Press; busy: boolean }) {
  const [read, setRead] = useState(false);
  const [name, setName] = useState("");
  const [wrong, setWrong] = useState(false);
  const c = v.contract!;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const ok = read && name.trim().length > 1;
    setWrong(!ok);
    if (ok) void press("sign", { read, name, hash: c.hash });
  };
  return (
    <>
      <h1>Read this before you sign</h1>
      <p>Take your time, and show it to anyone you like. Nothing counts until you and the brand have both signed this exact text.</p>
      <pre className="paper" tabIndex={0} aria-label="The contract">{c.body}</pre>
      <form onSubmit={submit} noValidate>
        <label className="tick"><input id="read" type="checkbox" checked={read} onChange={(e) => { setRead(e.target.checked); setWrong(false); }} /> I have read all of it</label>
        <label htmlFor="name">Type your full name to sign</label>
        <input id="name" className="line" autoComplete="off" maxLength={80} value={name} onChange={(e) => { setName(e.target.value); setWrong(false); }} />
        {wrong && <p className="wrong">Tick the box and type your name to sign.</p>}
        <button className="main" disabled={busy}>Sign the contract</button>
      </form>
      <div className="row"><MoreTime v={v} press={press} busy={busy} />
        <Sure label="Decide not to sign" ask="Turn the contract down? This closes the page." yes="Don't sign" busy={busy} act={() => void press("refuse")} /></div>
    </>
  );
}

function Person({ v, press, busy }: { v: PersonView; press: Press; busy: boolean }) {
  switch (v.stage) {
    case "invited": return <Join v={v} press={press} busy={busy} />;
    case "choice": return <Choose v={v} press={press} busy={busy} />;
    case "contract": return v.contract ? <Sign v={v} press={press} busy={busy} /> : <h1>Preparing your contract</h1>;
    case "chosen": return <><h1>Preparing your contract</h1><p>This takes a few seconds.</p></>;
    case "person_signed": case "signed": return (
      <>
        <h1>{v.stage === "signed" ? "Signed by both sides" : "You've signed"}</h1>
        <p>{v.stage === "signed" ? "Both signatures are under the text below. Keep a copy." : "The brand signs next. If it doesn't, the contract ends by itself and you're free."}</p>
        {v.contract && <><pre className="paper" tabIndex={0} aria-label="The contract">{v.contract.body}</pre><p className="sub">Signed by you as {v.contract.signed_as}.</p></>}
        <button type="button" className="quiet" onClick={() => print()}>Print or save a copy</button>
      </>);
    case "closed": { const [title, text] = WHY[v.closed_why ?? ""] ?? ["This has closed", "Nothing was agreed."]; return <><h1>{title}</h1><p>{text}</p></>; }
    default: return (
      <>
        <h1>Brands are making their offers</h1>
        <p>Offers are sealed. No brand can see another&apos;s, and you see them all at once when the time is up.</p>
        {v.minimum_cents !== null && <p>Your private minimum is {money(v.minimum_cents)}.</p>}
      </>);
  }
}

function Brand({ v, press, busy }: { v: BrandView; press: Press; busy: boolean }) {
  const o = v.offer;
  const story = <p>{v.card.title ? <>The story: {v.card.title}. </> : null}The creator has told us they are 18 or over, and wants to hear offers.</p>;
  if (v.stage === "offers") return (
    <>
      <h1>{o.status === "withdrawn" ? "You have no offer in" : `Your sealed offer: ${money(o.amount_cents)}`}</h1>
      {story}
      <p className="sub">{o.status === "withdrawn" ? "You can send a new one until the deadline."
        : `${v.last ? "" : "We filled this in from the terms you agreed beforehand. "}You can change it as often as you like until the deadline.`}</p>
      <Dollars id="offer" label={o.status === "withdrawn" ? "New offer" : "Change it to"} button="Send this offer" busy={busy}
        hint="One price for the whole job. It stays sealed until the deadline." send={(dollars) => void press("offer", { dollars })} />
      {o.status !== "withdrawn" && <Sure label="Withdraw the offer" ask="Take your offer back?" yes="Take it back" busy={busy} act={() => void press("withdraw")} />}
    </>);
  const [title, text] =
    v.signed ? ["Signed by both sides", `Your offer of ${money(o.amount_cents)} is now a contract.`]
    : o.status === "chosen" ? ["The creator chose you", "The contract is with them now. Nothing counts until both sides have signed."]
    : o.status === "withdrawn" ? ["You withdrew your offer", "There is nothing more to do."]
    : v.stage === "waiting" ? ["The creator is choosing", `Offers are closed. Yours was ${money(o.amount_cents)}.`]
    : ["Your offer wasn't chosen", "Thank you for taking part. We don't share the reason or the other offers."];
  return <><h1>{title}</h1><p>{text}</p></>;
}

const listed = (words: string[]) => words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : words[0] ?? "";

const COMPANY_OVER: Record<Exclude<CompanyView["stage"], "pitch">, [string, string]> = {
  declined: ["Thanks for telling us", "We won't write about this one again."],
  left: ["We won't write to you again", "Your address is deleted. We keep only a scrambled code of it, so that nobody here can write to you by mistake."],
  over: ["This has ended", "Offers are closed. There is nothing you need to do."],
};

function Company({ v, press, busy }: { v: CompanyView; press: Press; busy: boolean }) {
  const [offer, setOffer] = useState("");
  const [most, setMost] = useState("");
  const [maySign, setMaySign] = useState(false);
  const [wrong, setWrong] = useState("");
  const never = <Sure label="Never write to us" ask="Delete your address and never write again?" yes="Never write again" busy={busy} act={() => void press("never")} />;
  if (v.stage !== "pitch") {
    const [title, text] = COMPANY_OVER[v.stage];
    return <><h1>{title}</h1><p>{text}</p>{v.stage !== "left" && never}</>;
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const dollars = whole(offer), limit = whole(most);
    const problem = dollars === null || limit === null ? "Type both amounts as whole numbers of dollars, for example 2500."
      : dollars > limit ? "Your offer is above the most you would pay." : !maySign ? "Tick the box to go on." : "";
    setWrong(problem);
    if (!problem) void press("bid", { dollars: dollars!, most: limit!, may_sign: maySign });
  };
  return (
    <>
      <h1>A creator is open to offers</h1>
      <p>A clip about {v.topics?.length ? listed(v.topics) : "everyday life"} is spreading right now. The person behind it{v.country && v.country !== "unknown" ? ` (${v.country})` : ""} is
        18 or over and has agreed to hear paid offers. We thought of {v.company} because {v.why}.</p>
      <ul className="terms">
        <li>One short video, published within 7 days of signing</li>
        <li>You may use it for 3 months, with no exclusivity on either side</li>
        <li>The creator has the last word on the idea, and it is labelled as an ad</li>
      </ul>
      <p>Every brand sends one sealed offer, and the creator picks one or none. You learn which clip it is once your offer is in.</p>
      <form onSubmit={submit} noValidate>
        <label htmlFor="bid">Your offer for the whole job</label>
        <div className="amount"><span aria-hidden>$</span>
          <input id="bid" inputMode="numeric" autoComplete="off" maxLength={11} value={offer} onChange={(e) => { setOffer(e.target.value); setWrong(""); }} /></div>
        <label htmlFor="most">The most you would pay for one video</label>
        <div className="amount"><span aria-hidden>$</span>
          <input id="most" inputMode="numeric" autoComplete="off" maxLength={11} value={most} onChange={(e) => { setMost(e.target.value); setWrong(""); }} aria-describedby="most-hint" /></div>
        <p id="most-hint" className="sub">Private. If the creator asks for more than your offer, we say yes only up to this amount.</p>
        <label className="tick"><input id="maysign" type="checkbox" checked={maySign} onChange={(e) => { setMaySign(e.target.checked); setWrong(""); }} /> I may make this offer for {v.company}</label>
        {wrong && <p className="wrong" role="alert">{wrong}</p>}
        <button className="main" disabled={busy}>Sign up and send the offer</button>
      </form>
      <div className="row"><button type="button" className="quiet" disabled={busy} onClick={() => void press("not_now")}>Not this time</button>{never}</div>
    </>
  );
}

function Messages({ v, press, busy }: { v: DealView; press: Press; busy: boolean }) {
  const [text, setText] = useState("");
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (text.trim() && await press("message", { text: text.trim() })) setText("");
  };
  return (
    <section className="ask">
      <h2>Questions</h2>
      {v.messages.map((m) => <div key={m.id} className="qa"><p>{m.text}</p><p>{m.answer ?? "We're reading this."}</p></div>)}
      <form onSubmit={(e) => void send(e)}>
        <label htmlFor="message">Write to us</label>
        <textarea id="message" rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
        <p className="sub">A message can&apos;t change an offer or a contract. Only the buttons above do that.</p>
        <button className="quiet" disabled={busy || !text.trim()}>Send</button>
      </form>
    </section>
  );
}

const DUE: Record<string, string> = {
  invited: "This page closes", offers: "Offers open", pitch: "Offers close", choice: "The offers end", contract: "The contract ends",
};

export function Deal() {
  const { key, view: v, lost, offline, skew, said, press, busy } = useDeal();
  const main = useRef<HTMLElement>(null);
  const stage = v?.stage;
  const before = useRef(stage);
  useEffect(() => {                                    // a new step starts at the top, and a screen reader hears it
    if (before.current && stage && before.current !== stage) { scrollTo(0, 0); main.current?.focus(); }
    before.current = stage;
  }, [stage]);

  if (key === null) return null;
  if (!key || lost) return (
    <main><h1>{key ? "This link doesn't work" : "This page needs your private link"}</h1>
      <p>{key ? "It may have ended, or part of it may be missing. Open the link from the message again." : "Open the link from the message we sent you."}</p></main>);
  if (!v) return <main><p className="empty">{offline ? "We can't reach the page. Trying again." : "Opening your page."}</p></main>;

  const over = ["signed", "closed", "over", "left", "declined"].includes(v.stage);
  const answer = said || (v.last?.done ? v.last.answer : ""), ends = DUE[v.stage];
  return (
    <>
      <p className="test">This is a test. No real brand, money or contract is involved.</p>
      <main ref={main} tabIndex={-1}>
        {v.party === "person" && <Steps stage={v.stage} />}
        {v.stopped && !over && <p className="notice">Everything is paused right now. Your deadline is paused too.</p>}
        {offline && <p className="notice">We can&apos;t reach the page. Trying again.</p>}
        {!over && !v.stopped && ends && <Deadline due={v.due_at} skew={skew} speed={v.speed} what={ends} />}
        <p className={busy || answer ? "answer" : "unseen"} role="status">{busy ? "One moment." : answer}</p>
        {v.party === "person" ? <Person v={v} press={press} busy={busy || v.stopped} />
          : v.party === "company" ? <Company v={v} press={press} busy={busy || v.stopped} /> : <Brand v={v} press={press} busy={busy || v.stopped} />}
        {v.stage !== "closed" && !(v.party === "company" && over) && <Messages key={key} v={v} press={press} busy={busy || v.stopped} />}
        {v.party === "person" && v.closed_why !== "left" && (
          <section className="leave">
            <h2>Remove me</h2>
            <p>We delete your details, messages and any contract, and never write to you again.</p>
            <Sure label="Remove me" ask="Delete everything now? This can't be undone, and any offer or contract here ends." yes="Delete everything" busy={busy && !v.stopped} act={() => void press("leave")} />
          </section>)}
      </main>
    </>
  );
}
