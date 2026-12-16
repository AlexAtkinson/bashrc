# Graph Utility

The `graph` tool is a Python CLI utility for visualizing data in multiple formats.
The repository's utility sync copies it to `~/.bashrc.d/bin/graph`. Run it by
that path unless your system already adds that directory to `PATH`.

## Optional: Install Python Dependencies for HTML Output

For HTML/SVG chart generation with Plotly, install the optional dependency:

```bash
python3 -m venv "$HOME/.bashrc.d/bin/.venv"
"$HOME/.bashrc.d/bin/.venv/bin/pip" install -r "$HOME/.bashrc.d/bin/requirements.txt"
```

Without plotly, the tool still works perfectly for ASCII terminal output.

## Usage

### ASCII Bar Chart (default)

```bash
journalctl -t nordvpn-reconnector --since '7 days ago' -o short-iso -q | \
  awk '/; reconnecting$/ {n[substr($1,1,10)]++} END {for (d in n) print d, n[d]}' | \
  sort | "$HOME/.bashrc.d/bin/graph"
```

### Key-Value Pairs Format (default)

```bash
echo "2026-12-15 395
2026-12-14 4
2026-12-13 2" | "$HOME/.bashrc.d/bin/graph" --type bar
```

### CSV Format

```bash
cat data.csv | "$HOME/.bashrc.d/bin/graph" --format csv --type line
```

### JSON Format

```bash
echo '[{"date":"2026-12-15","count":395}]' | "$HOME/.bashrc.d/bin/graph" --format json --type pie
```

### Save as HTML (requires plotly)

```bash
echo "A 10
B 20
C 30" | "$HOME/.bashrc.d/bin/graph" --type bar --output chart.html
```

## Visualization Types

- **bar**: Bar chart (default)
- **line**: Line chart for time series
- **heatmap**: Heatmap visualization
- **pie**: Pie chart for proportions

## Input Formats

- **kvp**: Key-value pairs (default) - space or tab separated: `key value`
- **csv**: CSV with header row
- **json**: JSON object or array with key/value fields

## Examples

```bash
# Line chart from key-value pairs
"$HOME/.bashrc.d/bin/graph" --type line < data.txt

# Heatmap with custom width
"$HOME/.bashrc.d/bin/graph" --type heatmap --width 100 < data.txt

# Line chart with custom height
"$HOME/.bashrc.d/bin/graph" --type line --height 20 < data.txt

# Save pie chart as HTML
"$HOME/.bashrc.d/bin/graph" --format json --type pie --output results.html < data.json

# With title
"$HOME/.bashrc.d/bin/graph" --format csv --type bar --title "Reconnections by Day" < reconnects.csv
```

## Notes

- ASCII output is printed to stdout; HTML output is saved to a file
- Sorted keys are used for visualization (alphabetical by default)
- For time series data, sort your input by date before piping it to the tool
- Terminal width can be customized with `--width` (default: 80)
