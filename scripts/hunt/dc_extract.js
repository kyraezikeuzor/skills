// Run in a browser tab on a Direct Consideration issue page.
// Returns JSON: {issue_url, title, date, items:[{heading, cohort, blurb, link_text, url}]}
(() => {
  const skip = /directconsideration\.com|beehiiv\.com|twitter\.com|x\.com\/|linkedin\.com\/(?!jobs)|instagram\.com|tiktok\.com|youtube\.com|mailto:/i;
  const root = document.querySelector('#content-blocks') || document.querySelector('article') || document.body;
  const items = [];
  let heading = '', cohort = '', blurb = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
  for (let el = walker.currentNode; el; el = walker.nextNode()) {
    const tag = el.tagName;
    if (/^H[1-4]$/.test(tag)) { heading = el.innerText.trim(); cohort = ''; blurb = []; continue; }
    if (tag === 'P' || tag === 'LI') {
      const t = el.innerText.trim();
      if (/^Cohort:/i.test(t)) cohort = t.replace(/^Cohort:\s*/i, '');
      else if (t && !el.querySelector('a')) blurb.push(t);
    }
    if (tag === 'A' && el.href && !skip.test(el.href)) {
      const li = el.closest('li');
      items.push({
        heading, cohort,
        blurb: (li ? li.innerText.trim() : blurb.slice(-2).join(' ')).slice(0, 400),
        link_text: el.innerText.trim().slice(0, 120),
        url: el.href,
      });
    }
  }
  const time = document.querySelector('time');
  return JSON.stringify({
    issue_url: location.href.split('?')[0],
    title: document.title,
    date: time ? (time.getAttribute('datetime') || time.innerText) : '',
    items,
  });
})()
