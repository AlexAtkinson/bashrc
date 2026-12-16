#!/usr/bin/env python3
"""
Visualization CLI tool for graphing various data formats.

Supports multiple input formats (JSON, CSV, key-value pairs) and
multiple output visualization types (bar, line, heatmap, pie).

Examples:
    # ASCII bar chart from key-value pairs
    journalctl -t nordvpn-reconnector --since '7 days ago' -o short-iso -q | \\
        awk '/; reconnecting$/ {n[substr($1,1,10)]++} END {for (d in n) print d, n[d]}' | \\
        sort | graph --format kvp --type bar

    # Save as HTML from JSON
    echo '[{"date":"2026-12-08","count":42}]' | graph --format json --type line --output chart.html

    # Heatmap from CSV
    cat data.csv | graph --format csv --type heatmap --output heatmap.html
"""

import sys
import json
import argparse
import csv
from io import StringIO
from pathlib import Path
from typing import Dict, List, Tuple, Any
from datetime import datetime


class DataParser:
    """Parse various data formats into a standardized structure."""

    @staticmethod
    def parse_kvp(data: str) -> Dict[str, float]:
        """Parse key-value pairs (space or tab separated).

        Each line should be: key value
        Returns: {key: value_as_float}
        """
        result = {}
        for line in data.strip().split('\n'):
            if not line.strip():
                continue
            parts = line.strip().split(None, 1)
            if len(parts) >= 2:
                try:
                    result[parts[0]] = float(parts[1])
                except ValueError:
                    pass
        return result

    @staticmethod
    def parse_csv(data: str) -> Dict[str, float]:
        """Parse CSV format.

        Expects: header with 'key' and 'value' (or first two columns)
        """
        result = {}
        reader = csv.DictReader(StringIO(data))
        if reader.fieldnames is None:
            return result

        key_field = reader.fieldnames[0] if reader.fieldnames else None
        val_field = reader.fieldnames[1] if len(reader.fieldnames) > 1 else None

        for row in reader:
            if key_field and val_field:
                try:
                    result[row[key_field]] = float(row[val_field])
                except (ValueError, KeyError):
                    pass
        return result

    @staticmethod
    def parse_json(data: str) -> Dict[str, float]:
        """Parse JSON format.

        Accepts:
        - Object with key-value pairs: {key: value, ...}
        - Array of objects with 'key'/'label'/'date'/'name' and 'value'/'count' fields
        """
        result = {}
        try:
            parsed = json.loads(data)

            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    try:
                        result[k] = float(v)
                    except (ValueError, TypeError):
                        pass
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict):
                        # Try multiple field name variants
                        key = (item.get('key') or item.get('label') or 
                               item.get('name') or item.get('date'))
                        value = (item.get('value') or item.get('count') or 
                                item.get('amount'))
                        if key and value is not None:
                            try:
                                result[str(key)] = float(value)
                            except (ValueError, TypeError):
                                pass
        except json.JSONDecodeError:
            pass

        return result


class TextVisualizer:
    """Generate ASCII/text visualizations."""

    @staticmethod
    def bar_chart(data: Dict[str, float], width: int = 80) -> str:
        """Generate an ASCII bar chart.

        Args:
            data: {label: value}
            width: Terminal width
        """
        if not data:
            return "No data to visualize"

        lines = []
        max_val = max(data.values()) if data else 1
        label_width = min(max(len(k) for k in data.keys()), 20)
        bar_width = max(width - label_width - 15, 20)

        lines.append("╔" + "═" * (width - 2) + "╗")
        lines.append(f"║ {'Bar Chart':<{width - 4}}║")
        lines.append("╚" + "═" * (width - 2) + "╝")
        lines.append("")

        for label in sorted(data.keys()):
            value = data[label]
            percent = (value / max_val * 100) if max_val > 0 else 0
            bar_len = int(percent / 100 * bar_width)
            bar = "█" * bar_len + "░" * (bar_width - bar_len)
            lines.append(f"{label:<{label_width}} │{bar}│ {value:>8.0f} ({percent:>5.1f}%)")

        return "\n".join(lines)

    @staticmethod
    def line_chart(data: Dict[str, float], height: int = 15) -> str:
        """Generate an ASCII line chart.

        Args:
            data: {label: value}
            height: Height in lines
        """
        if not data:
            return "No data to visualize"

        values = list(data.values())
        max_val = max(values) if values else 1
        min_val = min(values) if values else 0

        lines = []
        lines.append("╔" + "═" * 70 + "╗")
        lines.append(f"║ {'Line Chart':<68}║")
        lines.append("╚" + "═" * 70 + "╝")
        lines.append("")

        range_val = max_val - min_val if max_val != min_val else 1

        for h in range(height, 0, -1):
            threshold_top = min_val + (range_val * h / height)
            threshold_bot = min_val + (range_val * (h - 1) / height)

            line = f"{max_val - (range_val * (height - h + 1) / height):>6.1f} │ "
            for i, (label, value) in enumerate(sorted(data.items())):
                if threshold_bot < value <= threshold_top:
                    line += "●"
                elif value > threshold_top:
                    line += "│"
                else:
                    line += " "
            lines.append(line)

        lines.append("       └" + "─" * (len(data) + 1))
        labels_line = "         " + " ".join(
            k[0] if len(k) > 0 else "?" for k in sorted(data.keys())
        )
        lines.append(labels_line)

        return "\n".join(lines)

    @staticmethod
    def heatmap(data: Dict[str, float], width: int = 80) -> str:
        """Generate an ASCII heatmap.

        Args:
            data: {label: value}
            width: Terminal width
        """
        if not data:
            return "No data to visualize"

        lines = []
        max_val = max(data.values()) if data else 1
        min_val = min(data.values()) if data else 0

        lines.append("╔" + "═" * (width - 2) + "╗")
        lines.append(f"║ {'Heatmap':<{width - 4}}║")
        lines.append("╚" + "═" * (width - 2) + "╝")
        lines.append("")

        range_val = max_val - min_val if max_val != min_val else 1

        for label in sorted(data.keys()):
            value = data[label]
            percent = ((value - min_val) / range_val * 100) if range_val > 0 else 0

            if percent >= 80:
                color_block = "██"
            elif percent >= 60:
                color_block = "▓▓"
            elif percent >= 40:
                color_block = "▒▒"
            elif percent >= 20:
                color_block = "░░"
            else:
                color_block = "  "

            lines.append(f"{label:<20} {color_block} {value:>8.1f} ({percent:>5.1f}%)")

        return "\n".join(lines)

    @staticmethod
    def pie_chart(data: Dict[str, float]) -> str:
        """Generate a text-based pie chart representation.

        Args:
            data: {label: value}
        """
        if not data:
            return "No data to visualize"

        lines = []
        total = sum(data.values())

        lines.append("╔" + "═" * 70 + "╗")
        lines.append(f"║ {'Pie Chart':<68}║")
        lines.append("╚" + "═" * 70 + "╝")
        lines.append("")

        for label in sorted(data.keys()):
            value = data[label]
            percent = (value / total * 100) if total > 0 else 0
            blocks = int(percent / 2)
            lines.append(f"{label:<20} │" + "█" * blocks + " " * (50 - blocks) + f"│ {percent:>5.1f}% ({value:>8.0f})")

        lines.append("")
        lines.append(f"Total: {total:>8.0f}")

        return "\n".join(lines)


class HTMLVisualizer:
    """Generate HTML/SVG visualizations using Plotly."""

    @staticmethod
    def bar_chart(data: Dict[str, float], title: str = "Bar Chart") -> str:
        """Generate HTML bar chart."""
        try:
            import plotly.graph_objects as go
        except ImportError as exc:
            raise SystemExit(
                "HTML output requires Plotly. See .bashrc.d/bin/README.md for setup."
            ) from exc

        labels = sorted(data.keys())
        values = [data[k] for k in labels]

        fig = go.Figure(data=[go.Bar(x=labels, y=values, marker_color="steelblue")])
        fig.update_layout(
            title=title,
            xaxis_title="Category",
            yaxis_title="Value",
            hovermode="x unified",
            height=600,
        )
        return fig.to_html()

    @staticmethod
    def line_chart(data: Dict[str, float], title: str = "Line Chart") -> str:
        """Generate HTML line chart."""
        try:
            import plotly.graph_objects as go
        except ImportError as exc:
            raise SystemExit(
                "HTML output requires Plotly. See .bashrc.d/bin/README.md for setup."
            ) from exc

        labels = sorted(data.keys())
        values = [data[k] for k in labels]

        fig = go.Figure(data=[go.Scatter(x=labels, y=values, mode="lines+markers", line=dict(color="steelblue", width=2))])
        fig.update_layout(
            title=title,
            xaxis_title="Category",
            yaxis_title="Value",
            hovermode="x unified",
            height=600,
        )
        return fig.to_html()

    @staticmethod
    def heatmap(data: Dict[str, float], title: str = "Heatmap") -> str:
        """Generate HTML heatmap."""
        try:
            import plotly.graph_objects as go
        except ImportError as exc:
            raise SystemExit(
                "HTML output requires Plotly. See .bashrc.d/bin/README.md for setup."
            ) from exc

        labels = sorted(data.keys())
        values = [data[k] for k in labels]

        fig = go.Figure(
            data=[go.Heatmap(z=[values], x=labels, colorscale="Viridis")]
        )
        fig.update_layout(
            title=title,
            xaxis_title="Category",
            height=300,
        )
        return fig.to_html()

    @staticmethod
    def pie_chart(data: Dict[str, float], title: str = "Pie Chart") -> str:
        """Generate HTML pie chart."""
        try:
            import plotly.graph_objects as go
        except ImportError as exc:
            raise SystemExit(
                "HTML output requires Plotly. See .bashrc.d/bin/README.md for setup."
            ) from exc

        labels = sorted(data.keys())
        values = [data[k] for k in labels]

        fig = go.Figure(data=[go.Pie(labels=labels, values=values)])
        fig.update_layout(title=title, height=600)
        return fig.to_html()


def main():
    parser = argparse.ArgumentParser(
        description="Visualize data in multiple formats and styles",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    parser.add_argument(
        "--format",
        choices=["kvp", "csv", "json"],
        default="kvp",
        help="Input data format (default: kvp)",
    )
    parser.add_argument(
        "--type",
        choices=["bar", "line", "heatmap", "pie"],
        default="bar",
        help="Visualization type (default: bar)",
    )
    parser.add_argument(
        "--output",
        help="Output file (HTML). If not specified, prints ASCII to stdout",
    )
    parser.add_argument(
        "--title",
        help="Chart title",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=80,
        help="Terminal width for ASCII charts (default: 80)",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=15,
        help="Terminal height for ASCII line charts (default: 15)",
    )

    args = parser.parse_args()

    # Read from stdin
    try:
        input_data = sys.stdin.read()
    except KeyboardInterrupt:
        sys.exit(0)

    # Parse data
    parser_map = {
        "kvp": DataParser.parse_kvp,
        "csv": DataParser.parse_csv,
        "json": DataParser.parse_json,
    }
    data = parser_map[args.format](input_data)

    if not data:
        print("Error: No data could be parsed from input", file=sys.stderr)
        sys.exit(1)

    title = args.title or f"{args.type.capitalize()} Chart"

    # Generate visualization
    if args.output:
        # HTML output
        visualizer = HTMLVisualizer()
        viz_map = {
            "bar": visualizer.bar_chart,
            "line": visualizer.line_chart,
            "heatmap": visualizer.heatmap,
            "pie": visualizer.pie_chart,
        }
        html = viz_map[args.type](data, title)
        Path(args.output).write_text(html)
        print(f"Saved to {args.output}", file=sys.stderr)
    else:
        # ASCII output
        visualizer = TextVisualizer()
        viz_map = {
            "bar": visualizer.bar_chart,
            "line": visualizer.line_chart,
            "heatmap": visualizer.heatmap,
            "pie": visualizer.pie_chart,
        }
        
        if args.type == "line":
            output = viz_map[args.type](data, args.height)
        elif args.type == "pie":
            output = viz_map[args.type](data)
        else:
            output = viz_map[args.type](data, args.width)
        
        print(output)


if __name__ == "__main__":
    main()
