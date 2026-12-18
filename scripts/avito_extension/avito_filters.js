// Injected into the collector's search tab only. Never examine seller text as a filter.
globalThis.avitoFilters = (requested, repair=false) => {
  const expected=new URL(requested), actual=new URL(location.href)
  if (expected.origin!==actual.origin) throw Error("Unexpected search origin")
  const want=expected.searchParams, got=actual.searchParams
  const clean=s=>String(s||"").toLowerCase().replace(/ё/g,"е").replace(/\s+/g," ").trim()
  const norm=s=>clean(s).replace(/[^\p{L}\p{N}]/gu,"")
  const visible=e=>!!e?.getClientRects().length
  const controls={}, state={}, evidence={}, markers=[], options=[]
  const outside=e=>!e.closest('[data-marker="item"],[data-marker*="recommend" i],footer,[role="dialog"]')
  const marker=e=>e.getAttribute("data-marker")||""
  const elements=Array.from(document.querySelectorAll('input,[role="checkbox"],[role="switch"],[role="radio"]')).filter(outside)
  for(const el of elements) {
    const label=el.labels?.[0]||el.closest("label")||el.closest('[role="checkbox"],[role="radio"]')||el
    const parent=el.parentElement?.closest("[data-marker]")
    const name=[el.name,marker(el),marker(label),parent&&marker(parent),el.placeholder,el.getAttribute("aria-label")].join(" ")
    const txt=clean((label.innerText||el.getAttribute("aria-label")||
      (el.parentElement?.innerText?.length<100?el.parentElement.innerText:"")||"").slice(0,120))
    if (!visible(el) && !visible(label)) continue
    const toggle=/checkbox|radio|switch/.test(el.type||"")||el.hasAttribute("role")&&el.hasAttribute("aria-checked")
    if (toggle) {
      const checked=!!el.checked||el.getAttribute("aria-checked")==="true"
      if (/рейтинг|4[.,][5-9]|доставк/.test(txt)) options.push([txt.slice(0,65),checked])
      if (/4[.,]7(?!\d)/.test(txt) && !/до 4[.,]7/.test(txt)) {
        controls.f=el
        state.f=checked
      }
      if (/авито доставк|с доставкой авито|^с доставкой$/.test(txt) && !/сегодня|бесплат|скидк/.test(txt)) {
        controls.d=el
        state.d=checked
      }
    } else {
      if (markers.length<20) markers.push(name.trim().slice(0,100))
      if (/pmax|price.{0,28}(?:to\b|max|до(?:\s|$))|(?:max|to\b).{0,15}price/i.test(name) ||
          (/^до(?:\s|$)/i.test(el.placeholder||"") && /цен[аы]/i.test(el.parentElement?.parentElement?.innerText||""))) {
        controls.pmax=el
        state.pmax=Number(String(el.value||"").replace(/\D/g,""))===Number(want.get("pmax"))
      }
      if (/search-form\/suggest|search-input|search.*input|поиск по объявлениям/i.test(name) || el.name==="q") {
        controls.q=el
        state.q=norm(el.value)===norm(want.get("q"))
      }
    }
  }
  // Avito sometimes appends a model landing slug inside the selected category.
  // Strip only that terminal suffix; still require the query and the exact category.
  const path=u=>decodeURIComponent(u.pathname).replace(/^\/all\//,"/rossiya/")
    .replace(/\/(?:q-|category-)[^/]+\/?$/,"").replace(/\/$/,"").replace(/-ASg[^/]+$/,"")
  const ratingLabels=[]
  if (!controls.f) {
    const nodes=document.querySelectorAll('label,button,[role="button"],[aria-pressed],span')
    for (const e of nodes) {
      if (!outside(e) || !visible(e)) continue
      const label=clean(e.innerText)
      if (label.length>65 || !/рейтинг|4[,.]7/.test(label)) continue
      if (ratingLabels.length<6 && !ratingLabels.includes(label)) ratingLabels.push(label)
      if (!/4[.,]7(?!\d)/.test(label) || /до 4[.,]7/.test(label)) continue
      const target=e.closest('label,[role="checkbox"],[role="switch"],[aria-pressed]')
      if (!target || !outside(target) || !/рейтинг/.test(clean(target.innerText))) continue
      const input=target.querySelector('input[type="checkbox"],input[type="radio"]')
      const flag=target.getAttribute("aria-checked")||target.getAttribute("aria-pressed")
      if (!input && flag===null) continue
      controls.f=input||target
      state.f=input?input.checked:flag==="true"
      break
    }
  }
  const required=["q","pmax","f","d","s"].filter(k=>want.has(k)||k==="f")
  const missing=[]
  if (path(actual)!==path(expected)) missing.push("route")
  if (Number(got.get("p")||1)!==Number(want.get("p")||1)) missing.push("p")
  for(const key of required) {
    const exact=want.has(key)&&got.getAll(key).length===1&&got.get(key)===want.get(key)
    if (state[key]===true) evidence[key]="control"
    else if (key!=="f" && state[key]!==false && exact) evidence[key]="url"
    else if (key==="q" && state.q!==false && !got.has(key) && norm(decodeURIComponent(actual.pathname).split("/q-")[1])===norm(want.get(key))) evidence[key]="path"
    else missing.push(key)
  }
  if (!want.has("d") && (state.d===true || got.get("d")==="1")) missing.push("d")
  const report={version:5,ratingLabels,missing,evidence,controls:state,markers:missing.length?markers:[],options:options.slice(0,8),
    path:path(actual).slice(0,160),keys:[...new Set(got.keys())].filter(k=>/^[a-zA-Z]{1,20}$/.test(k))}
  if (!repair || !missing.length || missing.some(k=>["route","q","p","s"].includes(k))) return report
  // Only operate on known filter fields; never submit a listing or contact form.
  for(const k of ["pmax","f","d"]) {
    const el=controls[k]
    if (!missing.includes(k)||!el||el.disabled || (k==="pmax" && !want.has(k))) continue
    if (k==="pmax") {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(el,want.get(k))
      el.dispatchEvent(new Event("input",{bubbles:true}))
      el.dispatchEvent(new Event("change",{bubbles:true}))
      el.blur()
    } else if ((state[k]===false && want.has(k)) || (k==="d" && !want.has(k) && state.d)) {
      el.click()
    } else continue
    report.edited=true
  }
  return report
}

globalThis.applyAvitoFilters = () => {
  const button=Array.from(document.querySelectorAll('button,[role="button"]')).find(el=>
    !el.disabled && el.getClientRects().length && (el.closest('form,aside,[data-marker*="filter" i]') || /объявлен|результат/i.test(el.innerText)) && !el.closest('[data-marker="item"],[role="dialog"]') &&
    /^показать(?:\s+[\d\s ]+)?(?:\s+(?:объявлени[еяй]|результат(?:ы|ов)?))?$/i.test(el.innerText.trim()))
  if (!button) return false
  button.click()
  return true
}
