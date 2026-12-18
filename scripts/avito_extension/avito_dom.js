globalThis.readAvito = detail => {
  const get = (root, selectors) => {
    for (const selector of selectors.split('|')) {
      const el = root.querySelector(selector)
      const value = el?.getAttribute('content') || el?.innerText || el?.textContent
      if (value?.trim()) return value.trim()
    }
    return null
  }
  function preview(root) {
    const primary = get(root,'[data-marker="item-description"]|[data-marker*="description" i]|[itemprop="description"]|[class*="description" i]')
    if (primary) return primary.slice(0,1500)
    // Never infer descriptions from a seller, neighboring cards or the entire listing.
    const candidates = Array.from(root.querySelectorAll("p, [data-marker*=snippet i], [class*=snippet i]"))
      .filter(el=>el.getClientRects().length && !el.closest('a,button,[data-marker*="seller" i],[data-marker*="price" i],footer'))
      .map(el=>el.innerText?.trim() || "")
      .filter(s=>s.length>=40 && !/отзыв|доставка от|на авито с/i.test(s))
      .sort((a,b)=>b.length-a.length)
    return candidates[0]?.slice(0,1500) || null
  }
  const outside = el => el.closest('[data-marker*="description" i],[itemprop="description"],footer,header,[data-marker*="recommend" i]') ||
    (detail && el.closest('[data-marker="item"]'))
  const visible = el => el.getClientRects().length && !outside(el)
  const text = el => [el.getAttribute("aria-label"),el.title,el.innerText].join(" ").replace(/\s+/g," ").trim()
  function delivery(root) {
    // A generic footer, page title or seller-written text is not a shipping promise.
    const nodes = Array.from(root.querySelectorAll('[data-marker*="delivery" i],[aria-label*="доставк" i],[title*="доставк" i],button,[role="button"]')).filter(visible)
    const negative = nodes.some(el=>/доставка (?:недоступна|отключена)|нет доставки|без доставки/i.test(text(el)))
    if (negative) return {delivery:false,delivery_source:"недоступна"}
    for (const el of nodes) {
      if (el.disabled || el.getAttribute("aria-disabled")==="true") continue
      const label = text(el)
      if (label.length>150) continue
      if (/^(купить|заказать|оформить) с доставкой\b/i.test(label+" ") ||
          /^(купить|заказать|оформить) с доставкой(?:\s|$)/i.test(label))
        return {delivery:true,delivery_source:"кнопка доставки"}
      if (!detail && (/^item\/delivery-badge/.test(el.getAttribute("data-marker")||"") ||
          /^(авито доставка|доставка авито|с авито доставкой)$/i.test(label)))
        return {delivery:true,delivery_source:"значок в выдаче"}
    }
    return {delivery:null}
  }
  function seller(root) {
    const link = Array.from(root.querySelectorAll('[data-marker="seller-info/name"],[data-marker="seller-link/link"],[data-marker="seller-name"],a[href*="/brands/"],a[href*="/user/"]')).find(visible)
    const block = link?.closest('[data-marker="seller-info"],[data-marker="item-view/seller-block"],[class*="seller-info"],[class*="sellerInfo"]')
    const scope = block || root
    let reviews = null
    const candidates = scope.querySelectorAll('a[href*="review"],[data-marker*="review" i],[itemprop="reviewCount"],[class*="reviews" i],[aria-label*="отзыв" i],a[href*="/brands/"],a[href*="/user/"]')
    for (const el of candidates) {
      if (outside(el)) continue
      const count = el.getAttribute("itemprop")==="reviewCount" && el.getAttribute("content")
      if (count && /^\d+$/.test(count)) { reviews=count; break }
      if (!visible(el)) continue
      const v = text(el)
      if (v.length>220 || /отзывы о товаре|отзывов о товаре/i.test(v)) continue
      const m = v.match(/(?:^|[^\d.,])(\d{1,3}(?: \d{3})+|\d+)\s*отзыв(?:ов|а)?(?:$|[^а-я])/i)
      if (m) { reviews=m[1]; break }
      if (/^(?:нет отзывов|пока нет отзывов)$/i.test(v)) reviews="0"
    }
    if (reviews===null && link) {
      let el=link
      for(let i=0;i<5 && el;i++,el=el.parentElement) {
        const t=el.innerText||""
        if (t.length>480) break
        const m=t.match(/(?:^|[^\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d+)\s*отзыв(?:ов|а)?(?:$|[^а-я])/i)
        if(m){reviews=m[1];break}
        if(el===root)break
      }
    }
    const score=Array.from(root.querySelectorAll('[data-marker="seller-info/rating"],[itemprop="ratingValue"],[data-marker="seller-rating/score"],[class*="rating-score"],[class*="ratingScore"]')).find(el=>!outside(el))
    return {...delivery(root),author:link?.innerText?.trim()||null,reviews,
      rating:score?.getAttribute("content")||score?.innerText?.trim()||null}
  }
  if (detail) {
    const params = '[data-marker="item-view/item-params"], [data-marker="item-view/params"], [class*="params-paramsList"]'
    const list = document.querySelector(params)
    return {
      ...seller(document),
      currentPrice: get(document,'[itemprop="price"]|[data-marker="item-view/item-price"]'),
      currentTitle: get(document,'[data-marker="item-view/title-info"]|h1'),
      description: get(document, '[data-marker="item-view/item-description"]|[data-marker="item-view/description"]|[itemprop="description"]'),
      attributes: list?.innerText.trim() || null,
      published: get(document,'[data-marker="item-view/item-date"]|[data-marker="item-view/item-date-text"]'),
    }
  }
  return Array.from(document.querySelectorAll('[data-marker="item"]'), root => ({
    ...seller(root),
    url: root.querySelector('a[data-marker="item-title"], [data-marker="item-title"] a, a[itemprop="url"]')?.href,
    title: get(root,'[data-marker="item-title"]|[itemprop="name"]'),
    price: get(root,'[itemprop="price"]|[data-marker="item-price"]'),
    location: get(root,'[data-marker="item-address"]|[data-marker="item-location"]|[class*="geo-root"]'),
    published: get(root,'[data-marker="item-date"]|[data-marker="item-date-text"]'),
    excerpt: preview(root)
  }))
}
