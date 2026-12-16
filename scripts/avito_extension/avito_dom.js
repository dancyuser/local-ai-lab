globalThis.readAvito = detail => {
  const get = (root, selectors) => {
    for (const selector of selectors.split('|')) {
      const el = root.querySelector(selector)
      const value = el?.getAttribute('content') || el?.innerText || el?.textContent
      if (value?.trim()) return value.trim()
    }
    return null
  }
  const seller = root => ({
    author: get(root, '[data-marker="seller-info/name"]|[data-marker="seller-link/link"]|[data-marker="seller-name"]|a[href*="/brands/"]|a[href*="/user/"]'),
    reviews: get(root, '[data-marker="seller-info/reviews"]|[data-marker="seller-info/summary"]|[itemprop="reviewCount"]|[data-marker*="reviews-count"]|a[href*="reviews"]|[class*="reviewsCount"]'),
    rating: get(root, '[data-marker="seller-info/rating"]|[itemprop="ratingValue"]|[data-marker="seller-rating/score"]|[class*="rating-score"]')
  })
  if (detail) {
    const params = '[data-marker="item-view/item-params"], [data-marker="item-view/params"], [class*="params-paramsList"]'
    const list = document.querySelector(params)
    return {
      ...seller(document),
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
    excerpt: get(root,'[data-marker="item-description"]|[class*="description-root"]')
  }))
}
