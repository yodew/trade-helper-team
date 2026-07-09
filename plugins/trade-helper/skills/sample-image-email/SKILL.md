---
name: sample-image-email
description: Generate professional English foreign-trade email templates from a folder of sample product images. Use when the user provides a directory containing sample photos, product images, packaging images, labels, or filenames and asks to draft outreach, inquiry response, quotation follow-up, sample offer, product introduction, catalog-style email content, or anti-spam-safe trade email copy.
---

# Sample Image Email

## Overview

Create natural English email content for international trade scenarios using the visual and filename clues in a sample image directory. The output must sound like a real sales or sourcing professional, avoid generic AI phrasing, and reduce spam-trigger risk.

## Workflow

1. Inspect the provided directory before drafting.
   - List image files and preserve the user's directory structure if it contains product categories.
   - Use filenames, subfolder names, visible labels, packaging, logos, materials, colors, dimensions, model numbers, and quantity clues.
   - If visual inspection is possible, inspect representative images. Prioritize cover images, packaging images, labels, close-ups, and files with names that imply model/specification details.
   - Do not invent exact specifications, certifications, prices, lead times, MOQ, or company claims unless the user provided them.

2. Infer the commercial context.
   - If the user's intent is explicit, match it exactly: first contact, inquiry reply, sample dispatch, quotation follow-up, catalog introduction, customer reactivation, or trade fair follow-up.
   - If the intent is not explicit, default to a warm product introduction email for a potential buyer.
   - Identify the likely product category from the folder and image evidence. If confidence is low, describe products generically as "the sample items" or "the attached sample options."

3. Draft with trade-standard structure.
   - Read `references/email-guidelines.md` before writing the final email.
   - Include 2-3 subject line options unless the user asks for body only.
   - Keep the email concise: normally 120-220 words for first outreach, 90-170 words for follow-ups.
   - Use a clear but low-pressure call to action.
   - Include a short "Assumptions / fields to confirm" section after the email when important product details are missing.

4. Run the anti-spam and naturalness check.
   - Remove exaggerated claims, salesy urgency, overused marketing terms, excessive punctuation, all-caps, emoji, link-heavy copy, and attachment-heavy wording.
   - Avoid phrases that sound AI-generated, such as "I hope this email finds you well" when it is not contextually justified, "game-changer", "cutting-edge", "unlock", "revolutionize", or "elevate your business."
   - Prefer concrete buyer value and practical next steps over hype.

## Output Format

When the user does not specify a format, return:

1. `Product cues used`: 3-6 concise bullets from the image directory.
2. `Subject options`: 2-3 natural subject lines.
3. `Email draft`: the complete English email.
4. `Optional follow-up line`: one short sentence for a later follow-up.
5. `Fields to confirm`: only if needed.

Do not include a long explanation of the writing process unless the user asks.

## Email Variants

Use the user's requested scenario when supplied. Otherwise choose the closest variant:

- First outreach: introduce the sample products, mention relevant visible features, and invite interest.
- Inquiry reply: acknowledge the buyer's request, confirm the product match, and ask for quantity, market, packaging, and target price if missing.
- Sample offer: emphasize sample availability, customization options if visible or provided, and shipping/contact next step.
- Quotation follow-up: reference the sample images or quotation neutrally and ask whether the buyer needs changes.
- Customer reactivation: be brief, practical, and based on new samples or updated options.

## Quality Bar

The final copy should read like it came from an experienced export sales representative:

- Professional, specific, and calm.
- Natural enough for a human sales inbox.
- Clear about what is known versus what needs confirmation.
- Safe for cold outreach: no manipulative urgency, no suspicious promises, no spammy formatting.
- Ready to paste into email after replacing contact and company fields.
