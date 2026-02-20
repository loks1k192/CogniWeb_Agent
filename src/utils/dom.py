"""DOM processing utilities for efficient token usage."""

from typing import List, Dict, Any


class DOMProcessor:
    """Extracts interactive elements from a live Playwright page via JavaScript injection."""

    def __init__(self, settings=None):
        self.settings = settings

    async def get_interactive_elements(self, page) -> List[Dict[str, Any]]:
        """Extract interactive elements from a live page using JavaScript injection.

        Each visible interactive element is tagged with ``data-agent-id`` so
        Playwright can reliably target the exact live DOM node.  Elements are
        sorted top-to-bottom by viewport position.

        Args:
            page: Playwright page object.

        Returns:
            List of dicts with keys: id, tag, text, selector.
        """
        try:
            elements = await page.evaluate("""
                () => {
                    const selectors = [
                        'button', 'a', 'input', 'select', 'textarea',
                        '[role="button"]', '[role="link"]', '[onclick]'
                    ];
                    const allElements = document.querySelectorAll(selectors.join(','));
                    const results = [];
                    let idCounter = 0;

                    allElements.forEach(element => {
                        const rect = element.getBoundingClientRect();
                        const style = window.getComputedStyle(element);
                        const isVisible = (
                            rect.width > 0 && rect.height > 0 &&
                            style.display !== 'none' &&
                            style.visibility !== 'hidden' &&
                            style.opacity !== '0'
                        );
                        if (!isVisible) return;

                        element.setAttribute('data-agent-id', idCounter);

                        let text = '';
                        if (element.value) {
                            text = element.value;
                        } else if (element.placeholder) {
                            text = `[Placeholder: ${element.placeholder}]`;
                        } else if (element.getAttribute('aria-label')) {
                            text = element.getAttribute('aria-label');
                        } else if (element.title) {
                            text = element.title;
                        } else {
                            text = element.innerText || element.textContent || '';
                        }

                        text = text.trim().replace(/\\s+/g, ' ').substring(0, 200);
                        const y = rect.top + window.scrollY;

                        results.push({
                            id: idCounter,
                            tag: element.tagName.toLowerCase(),
                            text: text,
                            selector: `[data-agent-id="${idCounter}"]`,
                            y: y,
                        });
                        idCounter++;
                    });

                    results.sort((a, b) => a.y - b.y);
                    return results.map(r => ({
                        id: r.id, tag: r.tag, text: r.text, selector: r.selector
                    }));
                }
            """)
            return elements if elements else []
        except Exception as e:
            print(f"Warning: Failed to extract interactive elements: {e}")
            return []
