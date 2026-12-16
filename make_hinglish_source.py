import pandas as pd

t = pd.read_csv("data/processed/test.csv")
s = t.groupby("category").sample(n=14, random_state=1)
s[["instruction", "category"]].to_csv("hinglish_source.csv", index=False)
print(len(s), "rows saved to hinglish_source.csv")