# How the GitHub grader keeps getting better

The free grader (`scanner/autograde.py`) uses a small learned model (`scanner/learn.py`, `models/grader.json`)
trained on labeled examples. More and better examples = better grades.

## 1. Your real PSA results (the best teacher)
When a card you bought comes back from PSA, add one line to `data/psa_results.csv`:

    ebay_item_id,card,paid,psa_grade,date_back,notes
    820460610094,Mickey Mouse - Wayward Sorcerer,315,10,2027-02-14,

The `ebay_item_id` is the number in the listing's eBay link. Those cards' original listing photos become the most
valuable training examples, because they show what a real 9 or 10 looked like in seller photos. Once there are
about 20, the grader can start learning to predict 9-vs-10 directly instead of only "in plastic / corners visible".

## 2. More labeled corners (Claude, occasionally)
`trainset` workflow -> label sheets on the `trainset` branch -> labels added to `data/labels.json`
(plastic 0/1; each corner c = clean, w = white/ding, u = can't see; overall good/maybe/unlikely/need).
Whitening is the weak spot: only 26 whitened corners so far. A labeling round aimed at whitened cards
would let the model take over whitening from the rules.

## 3. Retrain
`python -m scanner.learn test` (check), then `python -m scanner.learn train` and commit `models/grader.json`.
Then run the `autograde` workflow with force = yes to re-grade everything.

Current (Dec 10, 2026): 308 cards / 2,320 corners. Plastic detection 93% right, corner visible 87%;
overall "Good chance vs not" matches Claude 80%, same group 73%.
