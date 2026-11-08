# Demo food photos: prompts for Gemini (Nano Banana)

Twenty square food photos for the Karma Board and Cupboard tiles in the demo accounts.
Written 2026-11-08 against `karma/management/commands/seed_demo.py`. Save each result
under the file name given, drop the files into `static/img/food/`, and the seed command
picks them up once the `FOOD` table points at them.

## How to run the batch

1. Open Gemini, choose the image model (Nano Banana / Gemini 2.5 Flash Image), and start
   a **new chat** so the style stays consistent across the set.
2. Paste the **style preamble** below as the first message. Do not ask for an image yet.
3. Paste the prompts one at a time, in order. Each one starts with "Same style." so the
   model keeps the look of the first image.
4. If an image comes back with text, a brand, a hand, or more than one kind of food (for
   the single-food shots), reply "Same prompt, but remove the X" rather than starting over.
5. Download each image at full size and name it as listed. Any size is fine; Sean's
   Claude Code session crops and compresses them to 600 x 600.

## Style preamble (paste first)

> I am going to ask you for a series of food photographs, one at a time. They are tiles in a
> neighbourhood food-sharing app, so they must all look like they came from the same
> photographer. Every image: photorealistic, square 1:1 format, natural daylight from a
> window to one side, soft shadows, shot from directly above or a slight three-quarter angle,
> the food on a plain pale surface (light wood or off-white linen), the food filling about
> three quarters of the frame and centred, shallow depth of field, warm and appetising, the
> feel of a home kitchen rather than a studio or a supermarket. No people, no hands, no text,
> no labels, no logos, no packaging with writing on it, no props other than what I name.
> Reply "Ready" and wait for the first subject.

## Priority 1: foods on the demo board (4)

**spinach.jpg**
> Same style. A loose bunch of fresh spinach leaves, dark green, slightly damp, spilling out
> of an open brown paper bag that lies on its side. Overhead view.

**garlic.jpg**
> Same style. Three whole heads of garlic with papery white and purple skins, one with a
> clove broken away, on pale wood. Overhead view.

**eggs.jpg**
> Same style. Half a dozen brown eggs in an open plain cardboard egg carton, the other six
> cups empty, no printing on the carton. Slight three-quarter angle.

**swiss-cheese.jpg**
> Same style. A small stack of four slices of Swiss cheese with visible holes on a square of
> white baking paper, one slice folded over, on pale wood. Overhead view.

## Priority 2: the demo Cupboards (10)

**sugar.jpg**
> Same style. A small glass jar of white granulated sugar with the lid off and a little sugar
> spilled beside it, a wooden spoon resting in the jar. Three-quarter angle.

**olive-oil.jpg**
> Same style. A plain clear glass bottle of golden-green olive oil with a cork stopper and no
> label, a small shallow dish of oil beside it, on off-white linen. Three-quarter angle.

**salt.jpg**
> Same style. A small wooden salt cellar full of coarse flaky sea salt, a pinch of salt
> scattered on the surface next to it. Overhead view.

**pepper.jpg**
> Same style. A pile of whole black peppercorns on pale wood with a small plain wooden pepper
> grinder lying on its side beside them. Overhead view.

**hot-sauce.jpg**
> Same style. A plain glass bottle of red hot sauce with a black cap and no label, a few
> small fresh red chillies beside it, on pale wood. Three-quarter angle.

**butter.jpg**
> Same style. A block of pale yellow butter on a small white ceramic butter dish with one
> slice cut and lying beside it, a butter knife resting on the dish. Three-quarter angle.

**milk.jpg**
> Same style. A plain glass bottle of milk with a white cap and a half-full drinking glass of
> milk next to it, on off-white linen. Three-quarter angle.

**onions.jpg**
> Same style. Four whole yellow onions with crisp golden skins on pale wood, one cut in half
> showing the rings. Overhead view.

**rice.jpg**
> Same style. Uncooked long-grain white rice in a small open cloth sack with the top rolled
> down, a wooden scoop half buried in the rice, some grains spilled. Three-quarter angle.

**pasta.jpg**
> Same style. Dry pasta: a bundle of uncooked spaghetti tied with kitchen string and a small
> pile of dry penne beside it, on pale wood. Overhead view.

## Priority 3: category fallbacks (3)

These show for any food that has no photo of its own, including things a visitor adds during
a demo, so they should read as a category rather than one food.

**_dairy.jpg**
> Same style. A small group of dairy items together: a glass bottle of milk, a wedge of hard
> cheese, a block of butter on paper, and a small bowl of yoghurt, arranged on off-white
> linen. Three-quarter angle, nothing labelled.

**_pantry.jpg**
> Same style. Pantry staples together: three plain glass jars holding flour, dried beans and
> rice, a paper bag of sugar with the top folded, and a small jar of dried herbs, on a pale
> wooden shelf. Three-quarter angle, no labels.

**_other.jpg**
> Same style. A brown paper grocery bag standing upright, full, with the tops of a baguette,
> a leek and some leafy greens showing above the rim, on pale wood. Three-quarter angle. It
> should say "groceries" without any one food dominating.

## Optional (3)

**lemon-cupcakes.jpg** (Local Sellers: Alia's "Gluten-free lemon")
> Same style. Six lemon cupcakes with pale yellow swirled frosting and a thin curl of lemon
> zest on each, on a white plate, a cut lemon half beside the plate. Overhead view.

**tomato-jam.jpg** (Local Sellers: Grimley's "Heirloom tomato jam")
> Same style. A small glass jar of deep red tomato jam with a cloth-covered lid tied with
> string, no label, a spoonful of jam on a slice of bread beside it, two small heirloom
> tomatoes behind. Three-quarter angle.

**carrots.jpg** (replaces the stock photo on Sean's history)
> Same style. A bunch of fresh carrots with the green tops still on, tied with string, a
> little soil still on them, on pale wood. Overhead view.

## Still wanted (2026-11-08)

All twenty prompts above were generated and are in `static/img/food/`. One stock photo
remains wrong:

**potatoes.jpg** (James's Cupboard; the current file shows a market stall, not potatoes)
> Same style. Five or six whole unwashed potatoes with earthy brown skins, a little soil
> still on them, on pale wood. Overhead view.

## After generating

Send the files to the Claude Code session, or copy them into `static/img/food/` yourself.
The remaining step is to point the `FOOD` table in `seed_demo.py` at the new file names
(for example `("Spinach", C.PRODUCE, "spinach.jpg", False)`) and run `uv run manage.py
seed_demo` locally, then `deploy/reseed.sh` on the server.
