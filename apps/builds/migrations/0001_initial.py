import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True
    dependencies = [
        ("games", "0002_gamerequirement"),
        ("parts", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="BuildSession",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("budget_krw", models.PositiveIntegerField()),
                ("placement_option", models.CharField(choices=[("책상 위", "책상 위"), ("책상 아래", "책상 아래"), ("상관없음", "상관없음"), ("미니 PC", "미니 PC")], max_length=16)),
                ("rgb_option", models.CharField(choices=[("화려", "화려"), ("보통", "보통"), ("없음", "없음")], max_length=16)),
                ("cooling_option", models.CharField(choices=[("수랭", "수랭"), ("공랭", "공랭")], max_length=16)),
                ("monitor_refresh_rate_hz", models.IntegerField(blank=True, null=True)),
                ("status", models.CharField(choices=[("in_progress", "진행중"), ("completed", "완료"), ("no_match", "상품없음")], default="in_progress", max_length=16)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "build_session"},
        ),
        migrations.CreateModel(
            name="BuildSessionGame",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("added_via", models.CharField(choices=[("initial", "최초 선택"), ("5.3_add_game", "게임 추가(5.3)")], max_length=16)),
                ("added_at", models.DateTimeField(auto_now_add=True)),
                ("build_session", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="builds.buildsession")),
                ("game", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="games.game")),
            ],
            options={"db_table": "build_session_game"},
        ),
        migrations.AddField(
            model_name="buildsession",
            name="games",
            field=models.ManyToManyField(related_name="build_sessions", through="builds.BuildSessionGame", to="games.game"),
        ),
        migrations.AddConstraint(
            model_name="buildsessiongame",
            constraint=models.UniqueConstraint(fields=("build_session", "game"), name="unique_session_game"),
        ),
        migrations.CreateModel(
            name="BuildSnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("step_type", models.CharField(choices=[("initial", "초기 추천"), ("4.1_add_budget", "금액 추가"), ("4.2_negotiate", "예산 타협"), ("5.1_frame", "프레임 추가"), ("5.2_capacity", "용량 업그레이드"), ("5.3_add_game", "게임 추가"), ("revert", "되돌리기")], max_length=24)),
                ("total_price_krw", models.PositiveIntegerField()),
                ("estimated_fps_summary", models.JSONField(blank=True, null=True)),
                ("explanation_text", models.TextField(blank=True)),
                ("is_current", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("build_session", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="snapshots", to="builds.buildsession")),
                ("cpu", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partcpu")),
                ("gpu", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partgpu")),
                ("motherboard", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partmotherboard")),
                ("ram", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partram")),
                ("storage", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partstorage")),
                ("psu", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partpsu")),
                ("cooler", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partcooler")),
                ("case", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="parts.partcase")),
            ],
            options={"db_table": "build_snapshot", "ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="buildsnapshot",
            index=models.Index(fields=["build_session", "is_current"], name="builds_snap_session_cur_idx"),
        ),
    ]
