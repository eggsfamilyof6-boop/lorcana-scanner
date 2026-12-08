from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import inch

ss = getSampleStyleSheet()
H1 = ParagraphStyle('h1', parent=ss['Title'], fontSize=20, spaceAfter=4)
SUB = ParagraphStyle('sub', parent=ss['Normal'], fontSize=10.5, textColor=colors.HexColor('#555555'), spaceAfter=10)
H2 = ParagraphStyle('h2', parent=ss['Heading2'], fontSize=14, spaceBefore=12, spaceAfter=4, textColor=colors.HexColor('#1f3a5f'))
B = ParagraphStyle('b', parent=ss['Normal'], fontSize=11, leading=15)
R = ParagraphStyle('r', parent=B, leftIndent=22, firstLineIndent=-22, spaceAfter=4)
Q = ParagraphStyle('q', parent=B, leftIndent=14, rightIndent=14, backColor=colors.HexColor('#f3f5f8'),
                   borderPadding=8, spaceBefore=6, spaceAfter=10, fontName='Helvetica-Oblique')

story = []
def h(t): story.append(Paragraph(t, H2))
def p(t): story.append(Paragraph(t, B)); story.append(Spacer(1, 4))
n = [0]
def rule(t):
    n[0] += 1
    story.append(Paragraph(f"<b>{n[0]}.</b>&nbsp;&nbsp;{t}", R))

story.append(Paragraph("Lorcana Card Buying Plan", H1))
story.append(Paragraph("Steven Egendorfer &middot; December 4, 2026 &middot; Every step and every rule, in one place", SUB))

h("The plan in six steps")
steps = [
 ["1", "Card list", "Track every card worth collecting, with its real value."],
 ["2", "Find", "Search eBay every day for every card on the list."],
 ["3", "Grade and rank", "Grade each listing's photos and rank them all into the Master List. Nothing gets cut."],
 ["4", "Watch", "Add the cards to your eBay watchlist so sellers send discounts."],
 ["5", "Negotiate", "Cards where a seller offered a discount or dropped the price go on the Negotiation List. Send one message per card."],
 ["6", "Buy", "Buy the ones that say yes and check out. You make the final call."],
]
t = Table([["Step", "What", "What happens"]] + steps, colWidths=[0.5*inch, 1.3*inch, 4.9*inch])
t.setStyle(TableStyle([
 ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1f3a5f')), ('TEXTCOLOR', (0,0), (-1,0), colors.white),
 ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'), ('FONTSIZE', (0,0), (-1,-1), 10.5),
 ('VALIGN', (0,0), (-1,-1), 'TOP'), ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#c8ced8')),
 ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f3f5f8')]),
 ('FONTNAME', (1,1), (1,-1), 'Helvetica-Bold'), ('BOTTOMPADDING', (0,0), (-1,-1), 5), ('TOPPADDING', (0,0), (-1,-1), 5)]))
story.append(t)

h("Step 1: The card list")
rule("Track every <b>Iconic</b>, every <b>Enchanted</b>, and the best promos (Challenge C1 and C2, D23, Disney Cruise). <b>Characters only</b>: no songs, actions, items or locations.")
rule("Add new cards of the same kind as each new set comes out.")
rule("For every card, keep the <b>market price</b> (TCGplayer), the <b>PSA 9 price</b> and the <b>PSA 10 price</b>.")
rule("Market prices update <b>every day</b>. PSA 9 and PSA 10 prices update <b>once a week</b>.")

h("Step 2: Find")
rule("Search eBay every day for every card on the list, so nothing good gets missed.")
rule("<b>Raw cards only.</b> Skip cards already graded by PSA, CGC, BGS, TAG, SGC, PCG, Beckett, ACE, AGS, HGA, CCC, MNT or GMA.")
rule("<b>English cards from US sellers only.</b>")
rule("Skip listings that call themselves a proxy, orica, custom, replica, metal card or art card.")
rule("<b>One card per listing.</b> Lots are left out for now.")
rule("<b>Seller feedback:</b> at least 95% positive and at least 5 ratings.")
rule("<b>Price never removes a card.</b> No price ceiling and no price cut-offs. We negotiate, so the asking price doesn't matter here.")

h("Step 3: Grade and rank (the Master List)")
rule("Grade every listing's photos the way PSA would: centering front and back, all 8 corners, all 4 edges, the surface (front foil most of all), flatness, and signs of a fake (wrong back, flat foil, blurry text, wrong number or set symbol).")
rule("Give every card a <b>chance of a PSA 9 or 10</b>. Be honest and conservative: a seller's \"Light Play\" label, glare or missing angles lower it.")
rule("<b>The 10 photos</b> are the front, the back, and all 8 corners (4 front, 4 back), <b>out of the sleeve</b>. A card on a backer card or a stand is out of the sleeve. A penny sleeve, toploader or case is not. A sharp, high-resolution full shot of one side, with no glare on the corners, counts for that side's 4 corners.")
rule("<b>Never cut a card.</b> Every card found goes on the Master List. Ranking decides the order, highest first, by:")
for s in ["chance of a 9 or 10 (75% or better goes to the top)",
          "photo quality (cards whose photos are too poor to judge still make the list, lower down, marked \"needs photos\")",
          "classic Disney character",
          "big gap between the raw price and the PSA 9 or 10 price",
          "asking price compared with market"]:
    story.append(Paragraph("&bull;&nbsp;&nbsp;" + s, ParagraphStyle('bl', parent=B, leftIndent=40, firstLineIndent=-10, spaceAfter=2)))
story.append(Spacer(1, 4))
rule("Grade each listing <b>once</b>. Grade it again only if the seller adds photos or changes the price. New listings are marked <b>NEW</b>. Listings that sell or end drop off the list.")

h("Step 4: Watch")
rule("Add the Master List cards to your <b>eBay watchlist</b>, best-ranked first. Watching is what makes sellers send offers and price-drop emails.")
rule("This is done through your Chrome, so it runs when your computer is on with Chrome open.")
rule("Remove cards that sell or end. If the watchlist hits eBay's limit, remove cards with no offer after about a week to make room.")

h("Step 5: Negotiate (the Negotiation List)")
rule("A card goes on the Negotiation List when its seller <b>sends you an offer</b> or <b>drops the price</b>. These are read from the Offers page in My eBay and the price-drop alerts.")
rule("<b>Target price: 90% of market, all-in.</b> All-in means price + shipping + 9% sales tax, with shipping to Queen Creek, AZ (85142). If the shipping isn't shown, the offer is one \"shipped\" total.")
rule("<b>Only ask for what's needed.</b> If the price is already at or under 90% all-in, don't ask about price. If the listing already shows a photo, don't ask for it.")
rule("Every message ends by saying you'll buy right away if the card checks out and you agree on the price.")
story.append(Spacer(1, 4))
t2 = Table([["Price", "Photos", "What happens"],
            ["At or under 90%", "All 10 shown", "Buy it. Accept the offer, no message."],
            ["At or under 90%", "Some missing", "Ask only for the missing photos."],
            ["Over 90%", "All 10 shown", "Ask for the 90% price only."],
            ["Over 90%", "Some missing", "Ask for the 90% price and the missing photos."]],
           colWidths=[1.5*inch, 1.4*inch, 3.8*inch])
t2.setStyle(t.getStyle() if hasattr(t,'getStyle') else TableStyle([]))
t2.setStyle(TableStyle([
 ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1f3a5f')), ('TEXTCOLOR', (0,0), (-1,0), colors.white),
 ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'), ('FONTSIZE', (0,0), (-1,-1), 10.5),
 ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#c8ced8')),
 ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f3f5f8')]),
 ('BOTTOMPADDING', (0,0), (-1,-1), 5), ('TOPPADDING', (0,0), (-1,-1), 5)]))
story.append(t2)
story.append(Spacer(1, 8))
p("<b>The message.</b> One message for every seller. Only the card, the price and the photo request change:")
story.append(Paragraph("Hi! I've been looking for a [card] and yours looks great. Would you be open to [price]? That's about what I can do right now. "
                       "[If so, could you send (only the missing photos), out of the sleeve?] If we can agree on a price [and the pictures look good], "
                       "I'll buy it right away. Appreciate it!", Q))
p("The price is written as \"$X plus $Y shipping\", \"$X shipped\" or \"$X with the free shipping\". When the price is already at or under 90%, "
  "the message only asks for the missing photos and says you'll buy at their price if they check out.")

h("Step 6: Buy")
rule("Buy the cards whose sellers say yes and whose photos check out.")
rule("<b>Nothing is sent, offered or bought until you say which ones.</b> You make the final call on every purchase.")

h("The daily dashboard (added Dec 7, 2026)")
p("One page to check each morning, refreshed after the 2:17 AM scan and the 4:47 AM grading. It only shows numbers and "
  "the to-do list; it never buys, offers or messages anyone (rule 25 still holds).")
for t in ["<b>Today:</b> a one- or two-screen summary: what to do today, the watchlist's direction this week, the biggest movers, boxes on a dip.",
          "<b>Booster boxes:</b> every set's box price and its day, week and month change, plus <b>Box EV</b> (what the cards in an average box "
          "are worth at TCGplayer market), <b>Base EV</b> (the same without Enchanted and Iconic) and the return per $1. Pull rates come from "
          "The Deck Box's opening counts; cards under $0.35 count as $0.",
          "<b>Card prices:</b> every watchlist card's TCGplayer market price, its day, week and month change, how far under its 90-day high "
          "(DIP = 10%+), and the 90% all-in buy price.",
          "<b>eBay prices:</b> every watchlist card's eBay raw, PSA 9 and PSA 10 prices and how they moved.",
          "<b>eBay listings:</b> the Master List and Negotiation List, ranked as in Steps 3 and 5. Fills in once eBay approves the developer account."]:
    story.append(Paragraph("&bull; " + t, B)); story.append(Spacer(1, 3))

h("Where things stand")
p("<b>Already built:</b> the card list (295 cards with prices, PSA 9 and 10 values and growth notes), the eBay matching and fake filters, "
  "the photo grading instructions, the daily grading task (4:47 AM), and the standard message.")
p("<b>To change to match this plan:</b> remove the old price rules (the 90% line as a filter, the 130% cap, the $200 cap and the PSA 9 rule), "
  "grade every listing found and remember the grades, add the weekly PSA 9 and 10 update, and build the watchlist and Negotiation List steps.")
p("<b>Blocker:</b> eBay rejected the developer account. Next: appeal the rejection (free), and run one free test to see if GitHub can read "
  "eBay's search pages on its own. If it can't, use your Chrome when your computer is on.")
p("<b>Separate from this:</b> the Morning brief keeps its Lorcana section to news, release dates, events and price trends. No deals.")

def footer(c, d):
    c.saveState(); c.setFont('Helvetica', 8.5); c.setFillColor(colors.HexColor('#888888'))
    c.drawString(0.75*inch, 0.5*inch, "Lorcana Card Buying Plan")
    c.drawRightString(7.75*inch, 0.5*inch, f"Page {d.page}"); c.restoreState()

doc = SimpleDocTemplate("Lorcana_Buying_Plan.pdf", pagesize=letter, leftMargin=0.75*inch, rightMargin=0.75*inch,
                        topMargin=0.7*inch, bottomMargin=0.8*inch, title="Lorcana Card Buying Plan", author="Claude for Steven Egendorfer")
doc.build(story, onFirstPage=footer, onLaterPages=footer)
