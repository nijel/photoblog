from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("posts", "0005_markdown_body")]

    operations = [migrations.RemoveField(model_name="entry", name="ppoi")]
