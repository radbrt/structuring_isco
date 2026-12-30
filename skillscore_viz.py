#%%
import pandas as pd

#%%
import os

print(os.listdir())
#%%
df = pd.read_csv("data/occupation_skill_scores_v2.csv")

#%%
df.head()

#%%

df_akademikere = df[df["occupation"] < 4000]
#%%
import matplotlib.pyplot as plt

plt.scatter(x=df_akademikere["analytical_pct"], y=df_akademikere["social_pct"])
# %%

df_akademikere.sort_values(by="analytical_only_share", ascending=False).head(10)
# %%
