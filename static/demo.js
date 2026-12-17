/* NeuroMPR PACS: online-demo banner. Does nothing unless the server runs in demo mode. */
(function(){
  function esc(s){ return String(s == null ? "" : s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
  function contactHtml(c){
    if (!c) return "";
    const e = esc(c);
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(c) ? `<a href="mailto:${e}">${e}</a>` : e;
  }
  function show(d){
    if (!d || document.getElementById("demoBanner")) return;
    const st = document.createElement("style");
    st.textContent = ".demoBanner{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:4px 12px;min-height:24px;"
      + "padding:3px 12px;background:#2a1f06;border-bottom:1px solid #8a6000;color:#ffcf6b;flex:none;text-align:center;"
      + "font:600 11px/1.35 'Inter',-apple-system,'Segoe UI',sans-serif;}"
      + ".demoBanner b{color:#ffb000;letter-spacing:1.5px;font-family:'Roboto Mono',Consolas,monospace;font-size:10.5px;}"
      + ".demoBanner a{color:#39d8ff;text-decoration:none;} .demoBanner a:hover{text-decoration:underline;}"
      + ".demoBanner .sep{color:#8a6000;}";
    document.head.appendChild(st);
    const bar = document.createElement("div");
    bar.id = "demoBanner";
    bar.className = "demoBanner";
    const parts = ["<b>ONLINE DEMO</b>", "<span>Sample BraTS research scans · not for clinical use · please don't upload real patient data</span>"];
    if (d.expires) parts.push(`<span>Available until ${esc(d.expires)}</span>`);
    if (d.contact) parts.push(`<span>Contact: ${contactHtml(d.contact)}</span>`);
    parts.push(`<a href="/demo-info" target="_blank" rel="noopener">About this demo</a>`);
    bar.innerHTML = parts.join('<span class="sep">|</span>');
    const host = document.querySelector(".app") || document.body;
    host.insertBefore(bar, host.firstChild);
    document.body.classList.add("demo");
    window.dispatchEvent(new Event("resize"));
  }
  window.NeuroDemo = { show: show, info: null };
  fetch("/api/me").then(r=> r.json()).then(j=>{ window.NeuroDemo.info = j.demo || null; show(j.demo); }).catch(()=>{});
})();
