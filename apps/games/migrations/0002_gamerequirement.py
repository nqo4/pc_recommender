import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("games", "0001_initial"),
        ("parts", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="GameRequirement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("spec_tier", models.CharField(choices=[("minimum", "최소사양"), ("recommended", "추천사양")], max_length=16)),
                ("os_text", models.CharField(blank=True, max_length=255)),
                ("cpu_text_raw", models.TextField(blank=True, help_text="Steam 원문 CPU 요구사항(비정형)")),
                ("gpu_text_raw", models.TextField(blank=True, help_text="Steam 원문 GPU 요구사항(비정형)")),
                ("ram_gb_required", models.IntegerField(blank=True, null=True)),
                ("storage_gb_required", models.IntegerField(blank=True, null=True)),
                ("directx_version", models.CharField(blank=True, max_length=16)),
                ("match_confidence", models.DecimalField(blank=True, decimal_places=3, max_digits=4, null=True)),
                ("match_status", models.CharField(choices=[("matched", "매칭됨"), ("unmatched", "매칭 실패"), ("manual_review", "수동 검수 필요")], default="unmatched", max_length=16)),
                ("parsed_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("game", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="requirements", to="games.game")),
                ("matched_cpu", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="parts.partcpu")),
                ("matched_gpu", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="parts.partgpu")),
            ],
            options={"db_table": "game_requirement"},
        ),
        migrations.AddConstraint(
            model_name="gamerequirement",
            constraint=models.UniqueConstraint(fields=("game", "spec_tier"), name="unique_game_spec_tier"),
        ),
    ]
