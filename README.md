# francescopozzoni.it

Gli articoli provengono da una cartella che contiene file markdown, al momento questa è collegata ad un'istanza di SilverBullet, tutto il resto della logica sta qui.

| Percorso | Contenuto |
| --- | --- |
| `site/pages/` | Home, 404 e indici dei raccoglitori |
| `site/template.html` | Struttura comune delle pagine |
| `site/static/` | File copiati così come sono: stile, font, `CNAME` |
| `builder/` | Container con pandoc e script di build |
| `docs/` | Sito compilato, pubblicato da GitHub Pages. Non va modificato a mano |

## Uso

```bash
./site.sh build                 # compila in docs/
docker compose up -d preview    # anteprima (container website-preview, porta 80)
./site.sh publish               # conferma, commit e push
```

## Quali note vengono pubblicate

Quelle con `status: published` e il tag di un raccoglitore:

```yaml
tags: blog
status: published
date: 2026-12-30
```

L'indirizzo dell'aritcolo nasce dal titolo della nota: `About this site` diventa `/blog/about-this-site`.

## Raccoglitore

I raccoglitori sono come delle categoria, per crearne una nuova basta aggiungere una pagina in `site/pages/`. Per esempio se volessi aggiungere delle ricette, creerò `site/pages/recipes.md`:

```markdown
---
title: Recipes
collection: recipe
---
{{ list: recipe }}
```

Le note con `tags: recipe` andranno in `/recipes/<slug>` e il menu si aggiorna da solo.
`{{ list: recipe, limit: 6 }}` mostra solo i primi elementi: prima quelli con data, dal più recente, poi gli altri in ordine alfabetico.
