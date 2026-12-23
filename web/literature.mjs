export const MAX_COMPARE = 5;
const base = /^(?:\d{4}\.\d{4,5}|[a-zA-Z][a-zA-Z.-]*\/\d{7})$/;
const clean = value => typeof value === "string" ? value.replace(/[\s\x00-\x1f\x7f-\x9f]+/g," ").trim() : "";

// Only join records from the same report window and version. Never export model text as metadata.
export function catalogue(papers, cards) {
  const source = new Map();
  for(const p of papers){
    if(!["current","baseline"].includes(p.window))continue;
    const ref=p.version||p.id;
    const previous=source.get(ref);
    if(!previous||(!previous.abstract&&p.abstract))source.set(ref,p);
  }
  const entries = new Map();
  for (const card of cards) {
    if (!base.test(card.id)) continue;
    const prefix="https://arxiv.org/abs/"+card.id;
    if (typeof card.url!=="string" || !card.url.startsWith(prefix)) continue;
    const suffix=card.url.slice(prefix.length);
    if (suffix && !/^v[1-9]\d{0,3}$/.test(suffix)) continue;
    const ref=card.id+suffix;
    const paper=source.get(ref);
    if(!paper || paper.id!==card.id || card.window!==paper.window || !clean(paper.title))continue;
    entries.set(card.id,{paper,card,ref,pinned:Boolean(suffix)});
  }
  return entries;
}

export function shortlist(ids, entries) {
  if (!Array.isArray(ids)) return [];
  return [...new Set(ids)].filter(id=>entries.has(id)).slice(0,MAX_COMPARE);
}

export function ris(records) {
  return records.map(({paper,ref})=>{
    const authors=Array.isArray(paper.authors)?paper.authors.map(clean).filter(Boolean):[];
    const year=clean(paper.published).match(/^\d{4}(?=-|$)/)?.[0];
    return ["TY  - RPRT","TI  - "+clean(paper.title),...authors.map(a=>"AU  - "+a),
      ...(year?["PY  - "+year]:[]),"DB  - arXiv","M3  - Preprint","AN  - "+ref,
      "UR  - https://arxiv.org/abs/"+ref,"ER  - ",""].join("\r\n");
  }).join("\r\n");
}
