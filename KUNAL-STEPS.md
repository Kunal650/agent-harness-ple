# Kunal steps — model hosting (Hinglish, simple)

Goal: Kaggle GPU par free model chalana, taaki GitHub Actions asli dev task run kar sake.
Total time: setup ~20-30 min, phir notebook 2-3 ghante chalta rahega. Paisa: ₹0.

## Step 1 — Notebook Kaggle par upload karo
1. kaggle.com kholo, login check karo (kunalkumarroshan).
2. Left menu **Code** → **New Notebook** → upar **File → Import Notebook** → `model_hosting_kaggle.ipynb` file choose karo (Muse file dega).
3. Notebook **Private** rakho (default private hota hai; public mat karo).

## Step 2 — Settings set karo (right side panel)
1. **Accelerator: GPU T4 x2** select karo.
2. **Internet: ON** karo.
3. Agar GPU quota warning aaye toh screenshot Muse ko bhejo, aage mat badho.

## Step 3 — Notebook run karo
1. Upar **Run All** dabao.
2. Pehli baar 15-25 min lagega (llama.cpp build + 16.8 GB model download).
3. Cells ek-ek karke green hote jayenge. Koi cell red/error ho toh ruk jao, error ka screenshot Muse ko bhejo. Khud fix mat karo.

## Step 4 — Do values GitHub secret mein dalo
Notebook ke aakhri hisse mein badi si box mein do values print hongi:
- `MODEL_BASE_URL = https://....lhr.life/v1`
- `MODEL_API_KEY = ple-....`

1. GitHub kholo: repo **Kunal650/agent-harness-ple** → **Settings** → **Secrets and variables** → **Actions**.
2. **New repository secret** → Name: `MODEL_BASE_URL`, Secret: upar wali URL paste → **Add secret**.
3. Phir se **New repository secret** → Name: `MODEL_API_KEY`, Secret: key paste → **Add secret**.
4. ⚠️ Ye dono values chat mein kabhi mat bhejna. Sirf GitHub secret mein dalna hai.

## Step 5 — Muse ko bolo "done"
Bas itna likho: **done**. Muse phir GitHub Actions par eval job chalayega.

## Step 6 — Notebook chalta rehne do (2-3 ghante)
- Kaggle tab band mat karo, notebook **Stop** mat karo jab tak Muse na bole "job khatam".
- Laptop sleep par mat dalo; charger laga rakho.
- Muse beech-beech mein status dega. Job khatam hote hi Muse bolega, tab notebook stop kar sakte ho (key usi ke saath khatam ho jayegi).

## Agar kuch atke
- GPU nahi mila / quota khatam: Muse ko batao, dusra time plan karenge.
- Tunnel URL print nahi hua: last cells ka screenshot bhejo.
- Secret galat dal gaya: wahi secret dobara edit karke sahi value dal do, Muse ko bata do.
